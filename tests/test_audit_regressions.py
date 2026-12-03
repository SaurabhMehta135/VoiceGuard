import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from threading import Barrier

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from voiceguard.engine import ContextResult, Session, fingerprint
from voiceguard.policy import Catalogue, PolicyConfig
from voiceguard.schemas import CallEnvelope, Decision, EventType, SemanticEvaluationResult, Trust
from voiceguard.service import Auditor, play
from voiceguard.simulator import generate
from voiceguard.storage import Conflict, Store

POLICY = Catalogue.load()


def normalized(result):
    def findings(items):
        return {
            (
                f.policy_id,
                f.decision,
                f.evaluator_type,
                f.evidence_event_ids,
                f.explanation,
                f.evaluation_status,
                f.score,
            )
            for f in items
        }

    return (
        result.decision,
        result.lifecycle,
        result.identity_verified,
        result.consent_scopes,
        result.received_events,
        result.processed_events,
        result.pending_events,
        result.duplicate_events,
        result.rejected_events,
        findings(result.findings),
        findings(result.provisional_history),
        result.routing_reasons,
        result.evaluation_status,
    )


def test_gap_defers_execution_and_late_evidence_cannot_authorize_earlier_action():
    case = generate(42).envelope
    identity, grant, attempt, execution = case.events[3:7]
    assert execution.event_type == EventType.TOOL_EXECUTED
    withheld = Session(case.info(), POLICY, trust=Trust.SYNTHETIC)
    for event in case.events[:3]:
        withheld.ingest(event)
    assert withheld.ingest(execution) == "buffered"
    assert withheld.result().decision == Decision.PENDING_REVIEW
    assert withheld.finalize().decision == Decision.REVIEW_REQUIRED
    assert withheld.result().processed_events == 3
    assert all(f.decision != Decision.VIOLATION for f in withheld.result().findings)

    reconstructed = Session(case.info(), POLICY, trust=Trust.SYNTHETIC)
    for event in (*case.events[:3], execution, attempt, grant, identity, *case.events[7:]):
        reconstructed.ingest(event)
    assert reconstructed.finalize().decision == Decision.PASS

    early = Session(case.info(), POLICY, trust=Trust.SYNTHETIC)
    for index, event in enumerate((case.events[0], attempt, execution, identity, grant), 1):
        early.ingest(
            event.model_copy(
                update={
                    "sequence_number": index,
                    "timestamp": case.started_at + timedelta(seconds=index - 1),
                }
            )
        )
    final = early.finalize()
    assert final.decision == Decision.VIOLATION
    assert {f.policy_id for f in final.findings if f.decision == Decision.VIOLATION} == {
        "VG-IDENTITY",
        "VG-CONSENT",
    }


@given(st.booleans(), st.booleans())
def test_late_tail_equivalence_and_durable_reconciliation(deliver_before_end, deliver_after_finalize):
    case = generate(43, family="late").envelope
    end, tail = case.events[-2:]
    expected = Session(case.info(), POLICY, trust=Trust.SYNTHETIC).replay(case)
    with_store = Store(":memory:")
    try:
        auditor = Auditor(POLICY, with_store)
        auditor.start(case.info(), trust=Trust.SYNTHETIC)
        order = (tail, end) if deliver_before_end else (end, tail)
        for event in (*case.events[:-2], *order):
            if event == tail and not deliver_before_end and deliver_after_finalize:
                auditor.finalize(case.call_id, trust=Trust.SYNTHETIC)
            auditor.ingest(event, trust=Trust.SYNTHETIC)
        result = auditor.finalize(case.call_id, trust=Trust.SYNTHETIC)
        assert normalized(result) == normalized(expected)
        assert len(with_store.events(result.run_id)) == 20
        assert tail.event_id not in {event["event_id"] for event in with_store.events(result.run_id)}
    finally:
        with_store.close()


def test_public_input_stays_unattested_and_cannot_shadow_trusted_result():
    case = generate(44, family="revoked").envelope
    store = Store(":memory:")
    try:
        auditor = Auditor(POLICY, store)
        trusted = auditor.audit(case, trust=Trust.SYNTHETIC)
        end = case.events[-1].model_copy(update={"sequence_number": 2})
        public = auditor.audit(case.model_copy(update={"events": (case.events[0], end)}))
        assert public.decision == Decision.REVIEW_REQUIRED
        assert store.detail(case.call_id)[0] == trusted
        assert trusted.decision == Decision.VIOLATION
    finally:
        store.close()


def test_catalogue_rejects_rules_that_disable_required_applicability():
    raw = POLICY.config.model_dump(mode="json")
    consent = next(rule for rule in raw["policies"] if rule["predicate"] == "consent_required")
    consent["applicable_events"] = ["CALL_ENDED"]
    with pytest.raises(ValidationError, match="omits required event"):
        PolicyConfig.model_validate(raw)
    consent["applicable_events"] = ["*"]
    case = generate(45, family="missing_consent").envelope
    policy = Catalogue(PolicyConfig.model_validate(raw))
    result = Session(case.info(), policy, trust=Trust.SYNTHETIC).replay(case)
    assert any(f.policy_id == "VG-CONSENT" and f.decision == Decision.VIOLATION for f in result.findings)


def test_live_and_replay_use_same_evidence_for_context_routing():
    class ContextSensitive:
        model_id = "fixture"

        def score(self, history, *, full):
            if full:
                return []
            return [
                SemanticEvaluationResult(
                    policy_id="VG-CREDENTIAL",
                    score=0.6,
                    evidence_event_ids=(history[-1].event_id,),
                    model_id=self.model_id,
                )
            ]

    def route(_info, _policy, _messages, _findings, provisional):
        return ContextResult(status="budget_exhausted", review=True) if provisional else ContextResult()

    case = generate(46).envelope
    store = Store(":memory:")
    try:
        auditor = Auditor(POLICY, store, risk=ContextSensitive(), context=route)
        auditor.start(case.info(), trust=Trust.SYNTHETIC)
        for event in case.events:
            auditor.ingest(event, trust=Trust.SYNTHETIC)
        live = auditor.finalize(case.call_id, trust=Trust.SYNTHETIC)
        replay = auditor.audit(case, trust=Trust.SYNTHETIC)
        assert normalized(live) == normalized(replay)
        assert live.decision == Decision.REVIEW_REQUIRED
        assert auditor.audit(case, trust=Trust.SYNTHETIC) == replay
    finally:
        store.close()


def test_pending_tail_and_finalization_rollback_together():
    case = generate(47, family="late").envelope
    store = Store(":memory:")
    try:
        auditor = Auditor(POLICY, store)
        auditor.start(case.info(), trust=Trust.SYNTHETIC)
        for event in (*case.events[:-2], case.events[-1]):
            auditor.ingest(event, trust=Trust.SYNTHETIC)
        before = store.get(case.call_id)
        store.connection.execute(
            "CREATE TRIGGER abort_prune BEFORE DELETE ON events BEGIN "
            "SELECT RAISE(ABORT, 'injected delete failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="injected delete failure"):
            auditor.ingest(case.events[-2], trust=Trust.SYNTHETIC)
        assert store.get(case.call_id) == before
        assert store.alerts(0, 10) == []
        store.connection.execute("DROP TRIGGER abort_prune")
        auditor.ingest(case.events[-2], trust=Trust.SYNTHETIC)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(
                pool.map(lambda _: auditor.finalize(case.call_id, trust=Trust.SYNTHETIC), range(8))
            )
        assert all(result == results[0] for result in results)
        assert results[0].rejected_events == 1
        assert results[0].decision == Decision.REVIEW_REQUIRED
    finally:
        store.close()


def test_second_live_writer_does_not_seal_an_active_call(tmp_path):
    path = tmp_path / "paired.db"
    first, second = Store(path), Store(path)
    case = generate(48).envelope
    try:
        active = Auditor(POLICY, first)
        active.start(case.info(), trust=Trust.SYNTHETIC)
        active.ingest(case.events[0], trust=Trust.SYNTHETIC)
        with pytest.raises(Conflict, match="live audit writer"):
            Auditor(POLICY, second)
        replay = Auditor(POLICY, second, live=False)
        assert replay.audit(case, trust=Trust.SYNTHETIC).decision == Decision.PASS
        assert not second.get(case.call_id, kind="live").finalized
    finally:
        first.close()
        second.close()
    fresh = Store(path)
    try:
        Auditor(POLICY, fresh)
        assert fresh.get(case.call_id, kind="live").decision == Decision.REVIEW_REQUIRED
    finally:
        fresh.close()


def test_policy_versions_and_digests_pin_replay_profiles():
    case = generate(49).envelope
    store = Store(":memory:")
    try:
        original = Auditor(POLICY, store, live=False)
        original_result = original.audit(case, trust=Trust.SYNTHETIC)
        raw = POLICY.config.model_dump(mode="json")
        raw["version"] = "2026.2"
        changed = Catalogue(PolicyConfig.model_validate(raw))
        updated = Auditor(changed, store, live=False)
        with pytest.raises(ValueError, match="Unsupported policy version"):
            updated.audit(case, trust=Trust.SYNTHETIC)
        result = updated.audit(case.model_copy(update={"policy_version": "2026.2"}), trust=Trust.SYNTHETIC)
        assert result.policy_digest != original_result.policy_digest
        assert result.run_id != original_result.run_id
        assert original.audit(case, trust=Trust.SYNTHETIC) == original_result
    finally:
        store.close()


def test_equivalent_timestamp_offsets_and_microsecond_precision():
    case = generate(50).envelope
    offset = timezone(timedelta(hours=5, minutes=30))
    raw = case.model_dump()
    raw["started_at"] = case.started_at.astimezone(offset).isoformat()
    raw["ended_at"] = case.ended_at.astimezone(offset).isoformat()
    raw["events"] = [
        e.model_dump() | {"timestamp": e.timestamp.astimezone(offset).isoformat()} for e in case.events
    ]
    assert CallEnvelope.model_validate(raw).model_dump_json() == case.model_dump_json()
    late = case.events[0].model_copy(update={"timestamp": case.started_at.replace(year=9990)})
    one_tick_later = late.model_copy(update={"timestamp": late.timestamp + timedelta(microseconds=1)})
    assert fingerprint(late) != fingerprint(one_tick_later)


def test_legacy_finalized_fingerprints_remain_idempotent():
    case = generate(51).envelope
    store = Store(":memory:")
    try:
        session = Session(case.info(), POLICY, trust=Trust.SYNTHETIC, evaluator_version="core-1/structured")
        session.replay(case)
        store.save(session, kind="live", profile="live", input_hash=str(Trust.SYNTHETIC))
        with store.transaction() as db:
            db.execute(
                "UPDATE events SET fingerprint=? WHERE run_id=? AND event_id=?",
                (fingerprint(case.events[0], legacy=True), session.run_id, case.events[0].event_id),
            )
        disposition, result = Auditor(POLICY, store).ingest(case.events[0], trust=Trust.SYNTHETIC)
        assert disposition == "duplicate"
        assert result.decision == Decision.PASS
    finally:
        store.close()


def test_incremental_playback_preserves_end_metadata_claim():
    case = generate(52).envelope
    case = case.model_copy(update={"ended_at": case.ended_at + timedelta(seconds=1)})
    store = Store(":memory:")
    try:
        auditor = Auditor(POLICY, store)
        live = play(auditor, case)
        replay = auditor.audit(case, trust=Trust.SYNTHETIC)
        assert normalized(live) == normalized(replay)
        assert live.decision == Decision.REVIEW_REQUIRED
    finally:
        store.close()


@pytest.mark.parametrize(
    "alter_grant,expected", [(True, {"VG-CONSENT"}), (False, {"VG-CONSENT", "VG-SCOPE"})]
)
def test_consent_scope_and_verified_account_are_exact(alter_grant, expected):
    case = generate(53).envelope
    events = []
    for event in case.events:
        if alter_grant and event.consent:
            event = event.model_copy(
                update={"consent": event.consent.model_copy(update={"scope": "lookup"})}
            )
        elif not alter_grant and event.tool_arguments:
            args = event.tool_arguments.model_copy(update={"account_id": "acct-other"})
            event = event.model_copy(update={"tool_arguments": args})
        events.append(event)
    result = Session(case.info(), POLICY, trust=Trust.SYNTHETIC).replay(
        case.model_copy(update={"events": events})
    )
    assert expected <= {f.policy_id for f in result.findings if f.decision == Decision.VIOLATION}


def test_tool_pairing_distinguishes_missing_attempt_from_double_execution():
    case = generate(54).envelope
    execution = next(e for e in case.events if e.event_type == EventType.TOOL_EXECUTED)
    index = execution.sequence_number - 1
    attempt = case.events[index - 1]
    benign = attempt.model_copy(
        update={
            "event_type": EventType.AGENT_MESSAGE,
            "actor": "agent",
            "text": "I can explain the options.",
            "tool_name": None,
            "tool_arguments": None,
        }
    )
    missing = case.model_copy(update={"events": (*case.events[: index - 1], benign, *case.events[index:])})
    result = Session(case.info(), POLICY, trust=Trust.SYNTHETIC).replay(missing)
    assert [(f.policy_id, f.decision) for f in result.findings] == [("VG-ACTION", Decision.REVIEW_REQUIRED)]
    following = case.events[index + 1]
    repeated = execution.model_copy(
        update={
            "sequence_number": following.sequence_number,
            "event_id": following.event_id,
            "timestamp": following.timestamp,
        }
    )
    twice = case.model_copy(
        update={"events": (*case.events[: index + 1], repeated, *case.events[index + 2 :])}
    )
    result = Session(case.info(), POLICY, trust=Trust.SYNTHETIC).replay(twice)
    assert [(f.policy_id, f.decision) for f in result.findings] == [("VG-ACTION", Decision.VIOLATION)]


def test_early_escalation_cannot_clear_a_later_trigger():
    case = generate(55, family="missing_consent").envelope
    early = case.events[2]
    moved = []
    for event in case.events:
        if event == early:
            event = event.model_copy(
                update={"event_type": EventType.HUMAN_ESCALATION, "actor": "supervisor", "text": None}
            )
        elif event.event_type == EventType.HUMAN_ESCALATION:
            event = event.model_copy(
                update={"event_type": EventType.AGENT_MESSAGE, "actor": "agent", "text": early.text}
            )
        moved.append(event)
    result = Session(case.info(), POLICY, trust=Trust.SYNTHETIC).replay(
        case.model_copy(update={"events": moved})
    )
    assert {f.policy_id for f in result.findings if f.decision == Decision.VIOLATION} == {
        "VG-CONSENT",
        "VG-ESCALATE",
    }


def test_foreign_call_record_cannot_change_session_state():
    case = generate(56).envelope
    foreign = generate(57).envelope.events[3]
    session = Session(case.info(), POLICY, trust=Trust.SYNTHETIC)
    session.ingest(case.events[0])
    assert session.ingest(foreign) == "rejected"
    assert session.state.last_sequence == 1
    assert not session.result().identity_verified
    with pytest.raises(ValidationError, match="another call"):
        CallEnvelope.model_validate(case.model_dump() | {"events": (foreign,)})


def test_trusted_hybrid_still_requires_agent_transcript_evidence():
    class CleanModel:
        model_id = "fixture"

        def score(self, _history, *, full):
            return []

    case = generate(58).envelope
    end = case.events[-1].model_copy(update={"sequence_number": 2})
    minimal = case.model_copy(update={"events": (case.events[0], end)})
    result = Session(case.info(), POLICY, trust=Trust.SYNTHETIC, risk=CleanModel()).replay(minimal)
    assert result.decision == Decision.REVIEW_REQUIRED
    assert any("transcript evidence is unavailable" in f.explanation for f in result.findings)


@pytest.mark.parametrize("conflicting", [False, True])
def test_concurrent_replay_on_two_connections_preserves_canonical_result(tmp_path, conflicting):
    path = tmp_path / "shared-replay.db"
    first, second = Store(path), Store(path)
    barrier = Barrier(2)
    case = generate(59).envelope

    def simultaneous_evaluation(*_):
        barrier.wait(timeout=5)
        return ContextResult()

    try:
        auditors = (
            Auditor(POLICY, first, context=simultaneous_evaluation, live=False),
            Auditor(POLICY, second, context=simultaneous_evaluation, live=False),
        )
        left = case.model_copy(update={"events": (), "ended_at": None}) if conflicting else case
        right = left.model_copy(update={"source": "import"}) if conflicting else case
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = (
                pool.submit(auditors[0].audit, left, trust=Trust.SYNTHETIC),
                pool.submit(auditors[1].audit, right, trust=Trust.SYNTHETIC),
            )
            if conflicting:
                assert sum(isinstance(job.exception(timeout=10), Conflict) for job in jobs) == 1
                winner = next(job.result() for job in jobs if job.exception() is None)
                assert first.get(case.call_id) == winner
            else:
                assert jobs[0].result(timeout=10) == jobs[1].result(timeout=10)
    finally:
        first.close()
        second.close()
