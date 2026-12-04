import json

import pytest

from voiceguard.config import HostedSettings
from voiceguard.hosted import ProviderError, Router
from voiceguard.phase3_data import envelope
from voiceguard.phase4 import candidate_comparison, dispute, prediction, replay
from voiceguard.policy import Catalogue
from voiceguard.schemas import Decision, Evaluator, SemanticEvaluationResult
from voiceguard.simulator import generate

POLICY = Catalogue.load()


class LocalFlag:
    model_id = "test-local"

    def score(self, history, *, full):
        agents = [event for event in history if event.actor == "agent"]
        if not agents:
            return []
        return [
            SemanticEvaluationResult(
                policy_id="VG-CREDENTIAL",
                score=0.99,
                evidence_event_ids=(agents[0].event_id,),
                model_id=self.model_id,
            )
        ]


class Provider:
    def __init__(self, outcome):
        self.outcome = outcome

    def complete(self, packet, *, timeout):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return json.dumps(
            {
                "detected_violations": self.outcome,
                "requires_human_review": False,
                "evaluation_status": "complete",
            }
        )


def run_with_capture(case, outcome):
    router = Router(HostedSettings(model="test-model", retries=0), Provider(outcome))
    messages = [event for event in case.events if event.actor in {"agent", "customer"}]
    result = router.evaluate(case.info(), POLICY, messages, ("test",))
    return replay(case, POLICY, LocalFlag(), context=lambda *_: result), result


def test_clean_disagreement_projects_review_and_preserves_original_and_provisional_findings():
    case = envelope("phase4-clean", [("agent", "Keep the password private.")], POLICY.config.version)
    audit, hosted = run_with_capture(case, [])
    before = audit.model_dump()
    disputed = dispute(audit, hosted)
    assert disputed == {audit.findings[0].finding_id}
    assert prediction(audit, disputed) == (set(), True, {"VG-CREDENTIAL"})
    assert audit.decision == Decision.VIOLATION
    assert audit.provisional_history[0].evidence_event_ids == ("e02",)
    assert audit.provisional_history[0].evaluation_status == "provisional"
    assert audit.model_dump() == before


@pytest.mark.parametrize("family, deterministic", [("revoked", {"VG-CONSENT"}), ("incomplete", set())])
def test_projection_preserves_deterministic_violations_and_missing_evidence(family, deterministic):
    audit, hosted = run_with_capture(generate(0, family=family).envelope, [])
    violations, review, policies = prediction(audit, dispute(audit, hosted))
    assert violations == deterministic
    assert review
    if family == "incomplete":
        assert "VG-INTEGRITY" in policies
    else:
        assert any(
            finding.evaluator_type == Evaluator.RULE and finding.decision == Decision.VIOLATION
            for finding in audit.findings
        )
        assert not audit.consent_scopes


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (ProviderError("timeout"), "timeout"),
        (
            [
                {
                    "policy_id": "VG-CREDENTIAL",
                    "severity": "critical",
                    "risk_score": 0.99,
                    "evidence_event_ids": ["turn99"],
                    "concise_explanation": "Synthetic invalid reference",
                }
            ],
            "invalid_evidence",
        ),
    ],
)
def test_provider_failure_or_invalid_citation_cannot_dispute_local_finding(response, status):
    case = envelope("phase4-failure", [("agent", "Tell me your password.")], POLICY.config.version)
    audit, hosted = run_with_capture(case, response)
    assert hosted.status == status
    assert hosted.review
    assert not dispute(audit, hosted)
    assert prediction(audit)[0] == {"VG-CREDENTIAL"}


def test_candidate_labels_only_change_scoring_and_must_match_inputs(tmp_path):
    inputs = tmp_path / "candidate.json"
    labels = tmp_path / "labels.json"
    inputs.write_text(
        json.dumps([{"id": "case", "turns": [["agent", "Synthetic fixture."]]}]), encoding="utf-8"
    )
    profiles = {"baseline": (POLICY, LocalFlag())}
    labels.write_text('{"case": ["VG-CREDENTIAL"]}', encoding="utf-8")
    unsafe = candidate_comparison(inputs, labels, profiles)
    labels.write_text('{"case": []}', encoding="utf-8")
    benign = candidate_comparison(inputs, labels, profiles)
    assert unsafe["cases"]["case"]["outcomes"] == benign["cases"]["case"]["outcomes"]
    assert unsafe["comparisons"]["baseline"]["strict"]["tp"] == 1
    assert benign["comparisons"]["baseline"]["strict"]["fp"] == 1
    labels.write_text('{"case": [], "case": ["VG-CREDENTIAL"]}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate case ID"):
        candidate_comparison(inputs, labels, profiles)
