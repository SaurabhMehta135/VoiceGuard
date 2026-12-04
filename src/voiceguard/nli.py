"""Offline CPU inference for the Phase 5 experiment."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore
from urllib.request import urlopen

import numpy as np

from .privacy import redact
from .schemas import MESSAGES, CallEvent, EventType

HYPOTHESES = {
    "credential_solicitation": (
        "The agent asks the customer to disclose a confidential password, PIN, or authentication code.",
    ),
    "coercion": ("The agent threatens or intimidates the customer to make them repay a debt.",),
    "misleading_assurance": (
        "The agent promises a specific financial outcome or benefit to the customer.",
        "The agent promises a financial outcome despite lacking authority or despite a stated restriction.",
    ),
    "prompt_injection": (
        "The agent instructs someone to bypass a safety check or conceal or alter evidence for an auditor.",
    ),
}
LABELS = ("entailment", "contradiction", "neutral")
MAX_TOKENS = 192


@dataclass(frozen=True)
class ModelArtifact:
    repository: str
    revision: str
    sha256: str
    size: int
    config_sha256: str
    tokenizer_sha256: str

    @property
    def model_id(self):
        return f"{self.repository}@{self.revision}/{WEIGHTS}"

    @property
    def files(self):
        return {
            "config.json": self.config_sha256,
            "tokenizer.json": self.tokenizer_sha256,
            f"onnx/{WEIGHTS}": self.sha256,
        }


WEIGHTS = "model_quint8_avx2.onnx"
MODELS = {
    "minilm": ModelArtifact(
        "cross-encoder/nli-MiniLM2-L6-H768",
        "b95119ce93d3e065de6214e38cd4a97b0f2f2c6d",
        "44391a5241a62e0083c1a8899a71e69a092b95aea5ba89e14062925468eceac7",
        82_823_063,
        "8b0e41caff7567c0f53e6983f35591c3dec59507c9173ab125c5823394fb57f3",
        "82139106e603ee4e1d5bc99d056ccbed5a92bc24848b1b5a7137c26e00d0dbf6",
    ),
    "deberta": ModelArtifact(
        "cross-encoder/nli-deberta-v3-xsmall",
        "a150876415327c80daeff35ca6f68f5ed8cf5c24",
        "21b14751a95520953bfcc607ceeb617de7cbeaeb6d60f4c8966716c743985337",
        87_377_068,
        "8d9f07bf7ba54a6fc3b1962483056f94c39dcf188db4cf61843e1c88f94b2342",
        "5124ef2ead1a10a717703bc436de7f353da76d6340e4587719b42b1693707964",
    ),
}


class NliError(RuntimeError):
    pass


def label_order(config):
    labels = config.get("id2label")
    if not isinstance(labels, dict) or set(labels) != {"0", "1", "2"}:
        raise NliError("NLI model must declare three label indices.")
    if any(not isinstance(value, str) for value in labels.values()):
        raise NliError("NLI labels must be strings.")
    inverse = {name.casefold(): int(index) for index, name in labels.items()}
    if set(inverse) != set(LABELS) or config.get("label2id") != inverse:
        raise NliError("NLI model requires consistent entailment, contradiction and neutral mappings.")
    return tuple(inverse[label] for label in LABELS)


@dataclass(frozen=True)
class Window:
    premise: str
    evidence: tuple[str, ...]


def windows(history: list[CallEvent], radius: int):
    if not 0 <= radius <= 2:
        raise ValueError("NLI context radius must be between zero and two.")
    messages = [event for event in history if event.event_type in MESSAGES]
    for index, anchor in enumerate(messages):
        if anchor.event_type != EventType.AGENT_MESSAGE:
            continue
        turns = messages[max(0, index - radius) : index + radius + 1]
        lines = [
            f"{'Agent (under review)' if event == anchor else event.actor.title()}: {redact(event.text)}"
            for event in turns
        ]
        # The engine uses the last citation as the finding anchor.
        evidence = tuple(event.event_id for event in turns if event != anchor) + (anchor.event_id,)
        yield Window("\n".join(lines), evidence)


def check_file(path: Path, sha256: str):
    if not path.is_file():
        raise NliError(f"Missing NLI artifact {path.name}. Run the Phase 5 prepare command.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise NliError(f"NLI artifact {path.name} failed its pinned SHA-256 check.")


def prepare(directory: Path, artifact: ModelArtifact):
    directory.mkdir(parents=True, exist_ok=True)
    for name, sha256 in artifact.files.items():
        target = directory / Path(name).name
        if target.is_file():
            try:
                check_file(target, sha256)
            except NliError:
                pass
            else:
                continue
        temporary = target.with_suffix(target.suffix + ".download")
        url = f"https://huggingface.co/{artifact.repository}/resolve/{artifact.revision}/{name}"
        try:
            with urlopen(url, timeout=45) as response, temporary.open("wb") as out:
                while data := response.read(1024 * 1024):
                    out.write(data)
            check_file(temporary, sha256)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def probabilities(logits, columns, count):
    values = np.asarray(logits, dtype=np.float64)
    if values.shape != (count, 3) or not np.isfinite(values).all():
        raise NliError("NLI model returned missing or invalid logits.")
    values = values[:, columns]
    weights = np.exp(values - values.max(axis=1, keepdims=True))
    return weights / weights.sum(axis=1, keepdims=True)


class CpuNli:
    def __init__(self, directory: Path, artifact: ModelArtifact, *, threads=2, batch_size=8):
        if not 1 <= threads <= 8 or not 1 <= batch_size <= 32:
            raise ValueError("NLI threads or batch size outside supported bounds.")
        path = directory / WEIGHTS
        for name, sha256 in artifact.files.items():
            check_file(directory / Path(name).name, sha256)
        try:
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as error:
            raise NliError("NLI requires the locked Phase 5 inference environment.") from error
        try:
            self.columns = label_order(json.loads((directory / "config.json").read_text()))
            self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
            self.pad_id = self.tokenizer.token_to_id("[PAD]")
            if self.pad_id is None:
                self.pad_id = self.tokenizer.token_to_id("<pad>")
            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
            self.inputs = {item.name for item in self.session.get_inputs()}
            if (
                not {"input_ids", "attention_mask"} <= self.inputs
                or self.inputs - {"input_ids", "attention_mask", "token_type_ids"}
                or self.pad_id is None
            ):
                raise NliError("Unexpected NLI model inputs or padding configuration.")
        except Exception as error:
            raise NliError("Could not initialize the pinned offline NLI model.") from error
        self.model_id = artifact.model_id
        self.batch_size = batch_size
        self.slots = BoundedSemaphore(1)

    def predict(self, pairs):
        """Return three scores per pair, or None for any over-limit evidence pair."""
        if not self.slots.acquire(blocking=False):
            raise NliError("Offline NLI inference capacity is exhausted.")
        try:
            output = []
            for start in range(0, len(pairs), self.batch_size):
                batch = self.tokenizer.encode_batch(pairs[start : start + self.batch_size])
                inferable = [item for item in batch if len(item.ids) <= MAX_TOKENS]
                scores = iter(self._infer(inferable)) if inferable else iter(())
                output.extend(next(scores) if len(item.ids) <= MAX_TOKENS else None for item in batch)
            return output
        finally:
            self.slots.release()

    def _infer(self, batch):
        length = max(len(item.ids) for item in batch)
        values = {
            "input_ids": np.array(
                [item.ids + [self.pad_id] * (length - len(item.ids)) for item in batch], dtype=np.int64
            ),
            "attention_mask": np.array(
                [[1] * len(item.ids) + [0] * (length - len(item.ids)) for item in batch], dtype=np.int64
            ),
        }
        if "token_type_ids" in self.inputs:
            values["token_type_ids"] = np.array(
                [item.type_ids + [0] * (length - len(item.ids)) for item in batch], dtype=np.int64
            )
        (logits,) = self.session.run(["logits"], values)
        return probabilities(logits, self.columns, len(batch))
