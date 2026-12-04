import json
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from math import exp, isfinite, log, sqrt
from pathlib import Path

from .policy import SEMANTIC

PARAMETER_VERSION = 1
FEATURES = ("word", "char", "context", "cues")
FEATURE_WEIGHTS = {"context": 0.5, "cues": 0.65}
WORD = re.compile(r"(?u)\b\w\w+\b")
SPACE_RUN = re.compile(r"\s\s+")


def terms(name: str, text: str):
    text = text.lower()
    if name == "char":
        text = SPACE_RUN.sub(" ", text)
        for size in (3, 4, 5):
            for start in range(len(text) - size + 1):
                yield text[start : start + size]
        return
    tokens = WORD.findall(text)
    yield from tokens
    if name != "cues":
        for first, second in zip(tokens, tokens[1:]):
            yield f"{first} {second}"


@dataclass(frozen=True, slots=True)
class FeatureBlock:
    name: str
    vocabulary: dict[str, int]
    idf: tuple[float, ...]
    coefficients: tuple[tuple[float, ...], ...]

    def transform(self, text: str):
        counts = Counter(
            self.vocabulary[term] for term in terms(self.name, text) if term in self.vocabulary
        )
        if counts:
            weights = [(index, (1 + log(counts[index])) * self.idf[index]) for index in sorted(counts)]
            norm = sqrt(sum(weight * weight for _, weight in weights))
            multiplier = FEATURE_WEIGHTS.get(self.name, 1.0)
            for index, weight in weights:
                yield weight / norm * multiplier, self.coefficients[index]


@dataclass(frozen=True, slots=True)
class Parameters:
    profile: str
    predicates: tuple[str, ...]
    intercepts: tuple[float, ...]
    blocks: tuple[FeatureBlock, ...]

    def scores(self, texts: list[str], columns: tuple[int, ...]) -> tuple[float, ...]:
        logits = [0.0] * len(columns)
        for block, text in zip(self.blocks, texts, strict=True):
            for weight, coefficients in block.transform(text):
                for output, column in enumerate(columns):
                    logits[output] += weight * coefficients[column]
        return tuple(
            1 / (1 + exp(-(value + self.intercepts[column])))
            for value, column in zip(logits, columns, strict=True)
        )


def numeric_vector(values, width):
    if len(values) != width or any(
        type(value) not in (int, float) or not isfinite(value) for value in values
    ):
        raise ValueError("invalid semantic parameter vector")
    return tuple(values)


@lru_cache(maxsize=3)
def load_parameters(directory: Path, variant: str) -> Parameters:
    path = directory / f"tfidf-{variant}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        predicates = tuple(data["predicates"])
        names = FEATURES if variant == "contextual" else FEATURES[:-1]
        if (
            data["version"] != PARAMETER_VERSION
            or data["variant"] != variant
            or predicates != tuple(sorted(SEMANTIC))
            or tuple(data["blocks"]) != names
            or not re.fullmatch(r"[0-9a-f]{64}", data["profile"])
        ):
            raise ValueError("invalid semantic parameter metadata")
        blocks = []
        for name in names:
            vocabulary, idf, coefficients = {}, [], []
            previous = ""
            for term, inverse_frequency, *row in data["blocks"][name]:
                if not isinstance(term, str) or term <= previous:
                    raise ValueError("invalid semantic vocabulary order")
                (frequency,) = numeric_vector([inverse_frequency], 1)
                if frequency <= 0:
                    raise ValueError("invalid semantic inverse document frequency")
                vocabulary[term] = len(vocabulary)
                idf.append(frequency)
                coefficients.append(numeric_vector(row, len(predicates)))
                previous = term
            if not vocabulary:
                raise ValueError("empty semantic vocabulary")
            blocks.append(FeatureBlock(name, vocabulary, tuple(idf), tuple(coefficients)))
        return Parameters(
            data["profile"], predicates, numeric_vector(data["intercepts"], len(predicates)), tuple(blocks)
        )
    except (KeyError, OSError, OverflowError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid bundled semantic parameters: {path.name}") from exc
