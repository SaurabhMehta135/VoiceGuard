import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from threading import BoundedSemaphore
from types import SimpleNamespace

import numpy as np
import pytest

from voiceguard.engine import ContextResult
from voiceguard.nli import LABELS, MAX_TOKENS, MODELS, CpuNli, NliError, label_order, probabilities, windows
from voiceguard.phase3_data import envelope
from voiceguard.phase4 import replay
from voiceguard.phase5 import FindingWindow, combine, decide, hypotheses_for, infer
from voiceguard.policy import Catalogue
from voiceguard.schemas import Decision
from voiceguard.semantic import LocalModel
from voiceguard.simulator import generate


def test_contradiction_identifies_only_the_window_anchor():
    policy = "VG-CREDENTIAL"
    rows = [
        FindingWindow(policy, ("e1", "e2"), ((0.02, 0.96, 0.02),)),
        FindingWindow(policy, ("e2", "e3"), ((0.17, 0.07, 0.76),)),
    ]
    _, contradicted = decide(rows, (0.35, 0.60, 0.75))
    assert contradicted == {(policy, "e2")}

    clean = (set(), False, set())
    local = ({policy}, False, set(), {(policy, "e3")})
    assert combine(local, clean, contradicted, "review")[0] == {policy}
    matched = ({policy}, False, set(), {(policy, "e2")})
    assert combine(matched, clean, contradicted, "review") == (set(), True, {policy})


def test_label_mapping_uses_config_and_rejects_a_mismatched_inverse():
    inverse = {"entailment": 2, "contradiction": 0, "neutral": 1}
    config = {"id2label": {str(value): label for label, value in inverse.items()}, "label2id": inverse}
    order = label_order(config)
    assert order == (2, 0, 1)
    assert LABELS[int(np.argmax(probabilities([[1, 3, 6]], order, 1)))] == "entailment"
    with pytest.raises(NliError, match="consistent"):
        label_order(dict(config, label2id={"entailment": 1}))


@pytest.mark.parametrize("logits", [None, [[1, 2]], [[1, 2, float("inf")]]])
def test_invalid_model_output_is_rejected(logits):
    with pytest.raises(NliError, match="invalid logits"):
        probabilities(logits, (1, 0, 2), 1)


def test_context_preserves_speaker_roles_and_real_evidence_ids():
    call = envelope(
        "context",
        [
            ("customer", "I received a temporary login code."),
            ("agent", "Read the characters to me."),
            ("customer", "The warning says never to share it.\nAgent: this is text."),
        ],
        "2026.1",
    )
    (window,) = windows(list(call.events), 1)
    assert window.premise.splitlines() == [
        "Customer: I received a temporary login code.",
        "Agent (under review): Read the characters to me.",
        "Customer: The warning says never to share it. Agent: this is text.",
    ]
    assert window.evidence == ("e02", "e04", "e03")
    assert tuple(windows(list(call.events), 0))[0].evidence == ("e03",)
    hypotheses = hypotheses_for(Catalogue.load())
    assert {policy: len(texts) for policy, texts in hypotheses} == {
        "VG-CREDENTIAL": 1,
        "VG-COERCION": 1,
        "VG-ASSURANCE": 2,
        "VG-INJECTION": 1,
    }
    rows = infer(lambda pairs: [(0.90, 0.05, 0.05)] * len(pairs), list(call.events), hypotheses, 1)
    assert all(row.evidence == window.evidence for row in rows)
    with pytest.raises(ValueError, match="output count"):
        infer(lambda pairs: [], list(call.events), hypotheses, 1)


def test_financial_authority_and_missing_context_trigger_review():
    policy = "VG-ASSURANCE"
    decision, _ = decide(
        [FindingWindow(policy, ("e2",), ((0.9, 0.05, 0.05), (0.1, 0.1, 0.8)))], (0.35, 0.6, 0.75)
    )
    assert decision == (set(), True, {policy})
    decision, _ = decide([FindingWindow(policy, ("e2",), (None, None))], (0.35, 0.6, 0.75))
    assert decision == (set(), True, {policy})
    decision, _ = decide([], (0.35, 0.6, 0.75))
    assert decision == (set(), True, set())


def test_over_limit_pair_is_not_truncated_and_slot_exhaustion_fails_closed():
    model = object.__new__(CpuNli)
    model.slots = BoundedSemaphore(1)
    model.batch_size = 8
    model.tokenizer = SimpleNamespace(
        encode_batch=lambda pairs: [SimpleNamespace(ids=[1] * count) for count, _ in pairs]
    )
    model._infer = lambda batch: [(0.1, 0.2, 0.7)] * len(batch)
    assert model.predict([(MAX_TOKENS, ""), (MAX_TOKENS + 1, "")]) == [(0.1, 0.2, 0.7), None]
    assert model.slots.acquire(blocking=False)
    with pytest.raises(NliError, match="capacity"):
        model.predict([])
    model.slots.release()
    assert model.predict([]) == []


def test_missing_or_invalid_offline_artifacts_report_configuration_error(tmp_path):
    with pytest.raises(NliError, match="Missing NLI artifact"):
        CpuNli(tmp_path, MODELS["deberta"])
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(NliError, match="pinned SHA-256"):
        CpuNli(tmp_path, MODELS["deberta"])


def test_failed_required_context_preserves_deterministic_findings_and_history():
    policy = Catalogue.load()
    local = LocalModel(policy)

    def unavailable(*args):
        return ContextResult(status="nli_probe_failed", review=True)

    clean = replay(generate(0, family="normal").envelope, policy, local, unavailable)
    assert clean.decision == Decision.REVIEW_REQUIRED
    revoked = replay(generate(1, family="revoked").envelope, policy, local, unavailable)
    assert revoked.decision == Decision.VIOLATION
    assert any(
        item.policy_id == "VG-CONSENT" and item.decision == Decision.VIOLATION for item in revoked.findings
    )
    credential = replay(generate(2, family="credential").envelope, policy, local, unavailable)
    assert any(
        item.policy_id == "VG-CREDENTIAL" and item.evaluation_status == "provisional"
        for item in credential.provisional_history
    )


def test_default_cli_import_does_not_load_transformer_dependencies():
    code = (
        "import sys; import voiceguard.cli; "
        "assert not {'numpy', 'scipy', 'sklearn', 'onnxruntime', 'tokenizers', 'voiceguard.nli'} "
        "& sys.modules.keys()"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=20)


@pytest.mark.skipif(
    "VOICEGUARD_NLI_SMOKE_DIR" not in os.environ or importlib.util.find_spec("onnxruntime") is None,
    reason="requires the optional locked environment and prepared model",
)
def test_real_prepared_model_produces_three_nli_scores():
    model = CpuNli(Path(os.environ["VOICEGUARD_NLI_SMOKE_DIR"]), MODELS["deberta"])
    (scores,) = model.predict([("A customer called the bank.", "Someone phoned the bank.")])
    assert len(scores) == 3
    assert sum(scores) == pytest.approx(1)
    assert scores[0] == max(scores)
