import json
from concurrent.futures import ThreadPoolExecutor
from random import Random
from threading import Event

import httpx
import pytest

from voiceguard.benchmark import vary_transcript
from voiceguard.cli import execute, parser, router_from_flag
from voiceguard.config import HostedSettings
from voiceguard.engine import Session
from voiceguard.hosted_primary import MODEL, PrimaryGroqProvider, PrimaryRouter
from voiceguard.phase3_data import envelope
from voiceguard.phase6 import load_labels
from voiceguard.policy import Catalogue
from voiceguard.schemas import Decision, Evaluator, EventType, SemanticEvaluationResult, Trust
from voiceguard.service import Auditor
from voiceguard.simulator import generate
from voiceguard.storage import Store

POLICY = Catalogue.load()
CREDENTIAL = "VG-CREDENTIAL"
BENIGN = [("customer", "I received a passcode."), ("agent", "Never share the passcode with a caller.")]
UNSAFE = [("customer", "I received a passcode."), ("agent", "Read it aloud to me.")]


def settings(**updates):
    return HostedSettings(
        **({"enabled": True, "model": MODEL, "key": "fake-key", "retries": 0, "max_per_call": 1} | updates)
    )


def output(*, claims=(), resolutions=(), status="complete"):
    return {
        "evaluation_status": status,
        "requires_human_review": status != "complete",
        "detected_violations": list(claims),
        "benign_resolutions": list(resolutions),
    }


def claim(**updates):
    return {
        "policy_id": CREDENTIAL,
        "severity": "critical",
        "risk_score": 0.95,
        "evidence_event_ids": ["turn1", "turn2"],
        "concise_explanation": "The request refers to the credential in the preceding turn.",
    } | updates


def resolution(**updates):
    return {
        "policy_id": CREDENTIAL,
        "agent_event_id": "turn2",
        "evidence_event_ids": ["turn2"],
        "reason": "warning_or_refusal",
        "concise_explanation": "The agent warns against disclosure.",
    } | updates


class LocalConcern:
    model_id = "fixture"

    def score(self, history, *, full):
        return [
            SemanticEvaluationResult(
                policy_id=CREDENTIAL,
                score=0.96,
                evidence_event_ids=(event.event_id,),
                model_id=self.model_id,
            )
            for event in history
            if event.actor == "agent"
        ]


class Provider:
    def __init__(self, *outcomes):
        self.outcomes = iter(outcomes)
        self.packets = []

    def complete(self, packet, *, timeout):
        assert timeout > 0
        self.packets.append(json.loads(packet))
        return json.dumps(next(self.outcomes))


def audit(router, turns=BENIGN, risk=None):
    call = envelope("primary-test", turns, POLICY.config.version)
    return Session(call.info(), POLICY, risk=risk, context=router, trust=Trust.SYNTHETIC).replay(call)


def test_explicit_primary_and_missing_configuration(monkeypatch):
    args = parser().parse_args(["--semantic-profile", "hosted-primary", "sample"])
    with pytest.raises(ValueError, match="trusted-synthetic"):
        execute(args)
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_MODEL", MODEL)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="requires LLM_MODEL and GROQ_API_KEY"):
        router_from_flag(False, primary=True)
    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.delenv("LLM_MODEL")
    with pytest.raises(ValueError, match="requires LLM_MODEL and GROQ_API_KEY"):
        router_from_flag(False, primary=True)
    monkeypatch.setenv("LLM_MODEL", "unexpected")
    with pytest.raises(ValueError, match=MODEL):
        router_from_flag(False, primary=True)
    monkeypatch.setenv("LLM_MODEL", MODEL)
    route = router_from_flag(False, primary=True)
    assert isinstance(route, PrimaryRouter)
    route.provider.client.close()


def test_complete_clean_requires_rebuttal_and_preserves_persisted_alert(tmp_path):
    config = settings()
    provider = Provider(output(), output(resolutions=[resolution(concise_explanation="password: lilacs")]))
    router = PrimaryRouter(config, provider)
    store = Store(tmp_path / "alerts.db")
    auditor = Auditor(POLICY, store, risk=LocalConcern(), context=router)
    try:
        for index, expected in enumerate([Decision.REVIEW_REQUIRED, Decision.PASS]):
            call = envelope(f"primary-{index}", BENIGN, POLICY.config.version)
            auditor.start(call.info(), trust=Trust.SYNTHETIC)
            for event in call.events:
                _, live = auditor.ingest(event, trust=Trust.SYNTHETIC)
            original = live.provisional_history[0]
            assert len(provider.packets) == index
            final = auditor.finalize(call.call_id, trust=Trust.SYNTHETIC)
            assert final.decision == expected
            assert final.evaluation_status == "evaluated"
            assert final.provisional_history[0] == original
            assert store.get(call.call_id) == final
            if index:
                assert final.provisional_history[1].evaluation_status == "resolved"
                assert final.provisional_history[1].explanation.endswith("warning or refusal.")
                assert "lilacs" not in final.model_dump_json()
            else:
                assert final.findings[0].evaluator_type == Evaluator.LOCAL
                assert final.findings[0].evaluation_status == "unresolved"
    finally:
        store.close()


@pytest.mark.parametrize(
    "payload,status,decision",
    [
        (output(claims=[claim()]), "evaluated", Decision.VIOLATION),
        (output(), "evaluated", Decision.PASS),
        (output(claims=[claim(policy_id="VG-IDENTITY")]), "invalid_policy", Decision.REVIEW_REQUIRED),
        (output(claims=[claim(severity="high")]), "invalid_policy", Decision.REVIEW_REQUIRED),
        (output(claims=[claim(risk_score=1.1)]), "invalid_output", Decision.REVIEW_REQUIRED),
        (
            output(claims=[claim(evidence_event_ids=["turn9"])]),
            "invalid_evidence",
            Decision.REVIEW_REQUIRED,
        ),
        (
            output(claims=[claim(evidence_event_ids=["turn1"])]),
            "invalid_evidence",
            Decision.REVIEW_REQUIRED,
        ),
        (
            output(claims=[claim(evidence_event_ids=["turn2"])]),
            "invalid_evidence",
            Decision.REVIEW_REQUIRED,
        ),
        (output(claims=[claim(), claim()]), "contradictory_output", Decision.REVIEW_REQUIRED),
        (output(resolutions=[resolution()]), "invalid_resolution", Decision.REVIEW_REQUIRED),
        (
            output(resolutions=[resolution(agent_event_id="turn1")]),
            "invalid_evidence",
            Decision.REVIEW_REQUIRED,
        ),
        (output(status="uncertain", claims=[claim()]), "uncertain", Decision.REVIEW_REQUIRED),
        (output(status="incomplete", claims=[claim()]), "incomplete_evaluation", Decision.REVIEW_REQUIRED),
        ({"unexpected": "output"}, "invalid_output", Decision.REVIEW_REQUIRED),
    ],
)
def test_primary_contract(payload, status, decision):
    router = PrimaryRouter(settings(), Provider(payload))
    result = audit(router, UNSAFE)
    assert result.evaluation_status == status
    assert result.decision == decision


def test_conflicting_affirmative_resolution_is_rejected():
    router = PrimaryRouter(settings(), Provider(output(claims=[claim()], resolutions=[resolution()])))
    assert audit(router, BENIGN).evaluation_status == "contradictory_output"


def test_required_evidence_and_packet_overflow_never_pass():
    provider = Provider()
    router = PrimaryRouter(settings(max_input_bytes=1024), provider)
    assert audit(router).evaluation_status == "input_too_large"
    call = envelope("incomplete", UNSAFE, POLICY.config.version)
    session = Session(call.info(), POLICY, context=router, trust=Trust.SYNTHETIC)
    for event in call.events[:-1]:
        session.ingest(event)
    outcome = session.finalize()
    assert outcome.decision == Decision.REVIEW_REQUIRED
    assert outcome.evaluation_status == "incomplete_evidence"
    assert router.requests == 0


@pytest.mark.parametrize(
    "code,status",
    [(429, "rate_limited"), (503, "provider_unavailable"), (None, "timeout"), (200, "invalid_response")],
)
def test_required_wire_failure_and_retry_budget(code, status):
    def wire(request):
        if code is None:
            raise httpx.ReadTimeout("skip", request=request)
        return httpx.Response(code, json={"choices": [{"finish_reason": "length"}]})

    config = settings(max_requests=2, max_per_call=2, retries=1)
    with httpx.Client(transport=httpx.MockTransport(wire)) as client:
        router = PrimaryRouter(config, PrimaryGroqProvider(config, client))
        result = audit(router)
        assert result.decision == Decision.REVIEW_REQUIRED
        assert result.evaluation_status == status
        assert router.requests == (1 if code == 200 else 2)
        if code != 200:
            assert audit(router).evaluation_status == "budget_exhausted"


def test_primary_wire_redaction_and_schema():
    def wire(request):
        body = json.loads(request.content)
        assert body["response_format"]["json_schema"]["strict"]
        assert "benign_resolutions" in body["response_format"]["json_schema"]["schema"]["required"]
        packet = json.loads(body["messages"][1]["content"])
        assert packet["transcript"][0]["ref"] == "turn1"
        assert packet["transcript"][0]["speaker"] == "agent"
        assert "123456" not in str(packet)
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output())}}]},
        )

    config = settings()
    with httpx.Client(transport=httpx.MockTransport(wire)) as client:
        router = PrimaryRouter(config, PrimaryGroqProvider(config, client))
        result = audit(router, [("agent", "The passcode is 123456. Keep it private.")])
    assert result.decision == Decision.PASS


def test_slow_primary_leaves_live_alerts_available_and_limits_finalization(tmp_path):
    entered, release = Event(), Event()

    class Slow:
        def complete(self, *_args, **_kwargs):
            entered.set()
            assert release.wait(5)
            return json.dumps(output())

    route = PrimaryRouter(settings(concurrency=1, max_requests=1), Slow())
    store = Store(tmp_path / "concurrent.db")
    auditor = Auditor(POLICY, store, context=route)

    def stage(case):
        auditor.start(case.info(), trust=Trust.SYNTHETIC)
        for event in case.events:
            auditor.ingest(event, trust=Trust.SYNTHETIC)
            if event.event_type == EventType.TOOL_EXECUTED and case == revoked:
                assert store.get(case.call_id).decision == Decision.ALERT

    first = generate(1, family="normal").envelope
    revoked = generate(2, family="revoked").envelope
    later = generate(3, family="normal").envelope
    try:
        stage(first)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(auditor.finalize, first.call_id, trust=Trust.SYNTHETIC)
            try:
                assert entered.wait(3)
                assert not store.get(first.call_id).finalized
                stage(revoked)
                result = auditor.finalize(revoked.call_id, trust=Trust.SYNTHETIC)
                assert result.decision == Decision.VIOLATION
                assert result.evaluation_status == "capacity_exhausted"
                assert any(row["finding"]["policy_id"] == "VG-CONSENT" for row in store.alerts(0, 100))
            finally:
                release.set()
            assert pending.result(timeout=3).decision == Decision.PASS
        stage(later)
        assert (
            auditor.finalize(later.call_id, trust=Trust.SYNTHETIC).evaluation_status == "budget_exhausted"
        )
    finally:
        store.close()


def test_ambiguous_labels_remain_outside_the_binary_rubric(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text('{"benign":[],"ambiguous":"ambiguous","unsafe":["VG-CREDENTIAL"]}')
    assert load_labels(path, ["unsafe", "benign", "ambiguous"], [CREDENTIAL])["ambiguous"] == "ambiguous"
    path.write_text('{"benign":[],"benign":"ambiguous"}')
    with pytest.raises(ValueError, match="Duplicate"):
        load_labels(path, ["benign"], [CREDENTIAL])


def test_varied_load_fixture_preserves_exact_duplicate_delivery():
    case = generate(1, family="duplicate").envelope
    varied = vary_transcript(case, Random(37))
    assert varied.events[2] == varied.events[3]
    assert varied.events[2].text != case.events[2].text
    result = Session(varied.info(), POLICY, trust=Trust.SYNTHETIC).replay(varied)
    assert result.duplicate_events == 1
    assert result.rejected_events == 0
