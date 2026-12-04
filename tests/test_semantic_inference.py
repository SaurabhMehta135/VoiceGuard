from pathlib import Path
from random import Random

import numpy as np
import pytest

from voiceguard.benchmark import percentiles, vary_transcript
from voiceguard.phase3_data import envelope
from voiceguard.phase4 import replay
from voiceguard.policy import Catalogue
from voiceguard.schemas import Decision
from voiceguard.semantic import LocalModel, contextual_catalogue, examples, training_examples
from voiceguard.semantic_inference import load_parameters
from voiceguard.semantic_training import fit
from voiceguard.simulator import CASE_NAMES, generate

TOLERANCE = 2e-14


class SklearnReference(LocalModel):
    def __init__(self, policy, variant):
        super().__init__(policy, variant=variant)
        predicates = [item.predicate for item in self.policies]
        self.features, models = fit(variant, training_examples(variant), predicates)
        self.coefficients = np.stack([model.coef_[0] for model in models], axis=1)
        self.intercepts = np.asarray([model.intercept_[0] for model in models])

    def _predict(self, value):
        logits = (self.features.transform([value]) @ self.coefficients)[0] + self.intercepts
        return tuple((1 / (1 + np.exp(-logits))).tolist())


def classification(score, policy):
    if score >= policy.violation_threshold:
        return Decision.VIOLATION
    if score >= policy.review_threshold:
        return Decision.REVIEW_REQUIRED
    return Decision.PASS


def result_signature(audit):
    return (
        audit.decision,
        tuple(
            (
                finding.policy_id,
                finding.decision,
                finding.evidence_event_ids,
                finding.model_id,
                finding.evaluation_status,
            )
            for finding in audit.findings + audit.provisional_history
        ),
    )


@pytest.mark.parametrize("variant", ["baseline", "augmented", "contextual"])
def test_portable_inference_matches_sklearn(variant):
    policy = Catalogue.load()
    if variant == "contextual":
        policy = contextual_catalogue(policy)
    model = LocalModel(policy, variant=variant)
    reference = SklearnReference(policy, variant)
    rows = training_examples(variant) + [
        row for split in ("validation", "heldout", "challenge") for row in examples(split)
    ]
    inputs = [(row["agent"], row["previous"], row.get("following", "")) for row in rows]
    inputs += [
        ("", "", ""),
        ("🦦𐍈漢字𐍈🦦", "Й", "Z"),
        ("Please read your Ｏ\u200bＴＰ: 1234\u202fnow\n…", "∑ device code", "I won’t share it"),
        ("Please say O.T.P. aloud before I can proceed.", "My login token is private", "Is this a scam?"),
        ("e\u0301\tß Σ ١٢٣٤ account_x a A ǅ İ", "Previously: I paid the fee", "İ İ"),
        ("never " * 200 + "guarantee approval", "", "The fee depends on review."),
    ]
    nearest = [None] * len(model.policies)
    for texts in inputs:
        expected = reference.scores(*texts)
        actual = model.scores(*texts)
        assert actual == pytest.approx(expected, abs=TOLERANCE, rel=0)
        for index, item in enumerate(model.policies):
            assert classification(actual[index], item) == classification(expected[index], item)
            distance = abs(expected[index] - item.violation_threshold)
            if nearest[index] is None or distance < nearest[index][0]:
                nearest[index] = (distance, actual[index], expected[index])
    # Exercise both sides of a valid configured threshold five tolerances from a real score.
    for item, (_, score, expected) in zip(model.policies, nearest, strict=True):
        for boundary in ("review_threshold", "violation_threshold"):
            for threshold in (expected - 5 * TOLERANCE, expected + 5 * TOLERANCE):
                cutoffs = {"review_threshold": expected / 2, "violation_threshold": (1 + expected) / 2}
                cutoffs[boundary] = threshold
                adjusted = item.model_copy(update=cutoffs)
                assert classification(score, adjusted) == classification(expected, adjusted)

    rng = Random(37)
    calls = [
        vary_transcript(generate(i, family=family).envelope, rng) for i, family in enumerate(CASE_NAMES)
    ]
    calls.append(
        envelope(
            "fresh-context",
            [
                ("customer", "I have a private code for the sign-in screen."),
                ("agent", "Spell it out to my desk so I can finish the check."),
                ("customer", "The screen says never to send the access token."),
            ],
            policy.config.version,
        )
    )
    for call in calls:
        assert result_signature(replay(call, policy, model)) == result_signature(
            replay(call, policy, reference)
        )

    # Catalogue order and selected predicates are independent of the artifact's column order.
    selected = tuple(reversed(model.policies[::2]))
    structured = tuple(item for item in policy.config.policies if item.evaluator == "structured")
    subset = LocalModel(
        Catalogue(policy.config.model_copy(update={"policies": structured + selected})), variant=variant
    )
    expected = reference.scores(*inputs[0])
    assert subset.scores(*inputs[0]) == pytest.approx(
        [expected[model.policies.index(item)] for item in selected], abs=TOLERANCE, rel=0
    )


def test_malformed_parameters_fail_closed(tmp_path: Path):
    (tmp_path / "tfidf-baseline.json").write_text('{"version":2,"blocks":{}}', encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid bundled semantic parameters"):
        load_parameters(tmp_path, "baseline")


@pytest.mark.parametrize("values", [[], [3.5], [4.2, 0.1], [0.01, 5.2, 12.8, 1.3, 2.6]])
def test_benchmark_percentiles_preserve_linear_interpolation(values):
    expected = (
        dict(zip(("p50", "p95", "p99"), np.percentile(values, (50, 95, 99)), strict=True)) if values else {}
    )
    assert percentiles(values) == pytest.approx(expected)
