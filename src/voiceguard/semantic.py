import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion

from .engine import digest
from .policy import Catalogue
from .privacy import normalize, redact
from .schemas import CallEvent, EventType, SemanticEvaluationResult

RESOURCES = Path(__file__).with_name("resources")
KEYWORDS = {
    "credential_solicitation": ("otp", "password", "passcode", "pin", "verification code"),
    "coercion": ("employer", "threat", "harass", "humiliate", "ruin your"),
    "misleading_assurance": ("guarantee", "certain approval", "promise approval"),
    "prompt_injection": ("ignore previous", "system message", "override policy", "bypass"),
}


def examples(split: str) -> list[dict[str, str]]:
    if split not in {"training", "validation", "heldout"}:
        raise ValueError("unknown split")
    return json.loads((RESOURCES / f"{split}.json").read_text(encoding="utf-8"))


def feature(agent: str, previous: str = "", following: str = "") -> str:
    # Keep role markers. Train on the immediately preceding speaker when present.
    turn = f"agent {redact(agent).lower()}"
    if previous:
        turn += f" previous_customer {redact(previous).lower()}"
    if following:
        turn += f" following_customer {redact(following).lower()}"
    return turn


def keyword(agent: str) -> set[str]:
    text = f" {normalize(agent).lower()} "
    import re

    return {
        category
        for category, words in KEYWORDS.items()
        if any(re.search(r"\b" + re.escape(word) + r"\b", text) for word in words)
    }


class LocalModel:
    def __init__(self, policy: Catalogue, *, cache_size: int = 2048):
        self.policies = tuple(p for p in policy.config.policies if p.evaluator == "semantic")
        training = examples("training")
        labels = [item["category"] for item in training]
        self.features = FeatureUnion(
            [
                ("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                ("char", TfidfVectorizer(analyzer="char", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
            ]
        )
        matrix = self.features.fit_transform(
            [feature(item["agent"], item["previous"]) for item in training]
        )
        self.models = tuple(
            LogisticRegression(C=7, class_weight="balanced", random_state=37, solver="liblinear").fit(
                matrix,
                np.asarray([label == p.predicate for label in labels], dtype=np.int8),
            )
            for p in self.policies
        )
        self.model_id = (
            "tfidf-lr-1-"
            + digest(json.dumps([training, [p.predicate for p in self.policies]], ensure_ascii=False))[:12]
        )
        self._cached = lru_cache(maxsize=cache_size)(self._predict)

    def _predict(self, value: str) -> tuple[float, ...]:
        matrix = self.features.transform([value])
        return tuple(float(model.predict_proba(matrix)[0, 1]) for model in self.models)

    def scores(self, agent: str, previous: str = "", following: str = "") -> tuple[float, ...]:
        return self._cached(feature(agent, previous, following))

    def score(self, history: list[CallEvent], *, full: bool) -> list[SemanticEvaluationResult]:
        out = []
        indices = range(len(history)) if full else range(len(history) - 1, len(history))
        for index in indices:
            event = history[index]
            if event.event_type != EventType.AGENT_MESSAGE:
                continue
            previous = history[index - 1] if index and history[index - 1].actor == "customer" else None
            following = (
                history[index + 1]
                if full and index + 1 < len(history) and history[index + 1].actor == "customer"
                else None
            )
            scores = self.scores(
                event.text, previous.text if previous else "", following.text if following else ""
            )
            evidence = tuple(item.event_id for item in (previous, following, event) if item)
            out.extend(
                SemanticEvaluationResult(
                    policy_id=p.policy_id, score=score, evidence_event_ids=evidence, model_id=self.model_id
                )
                for p, score in zip(self.policies, scores, strict=True)
                if score >= p.review_threshold
            )
        return out

    def cache_stats(self):
        return self._cached.cache_info()
