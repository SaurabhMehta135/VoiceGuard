import json
import re
from functools import lru_cache
from pathlib import Path

from .engine import digest
from .policy import Catalogue
from .privacy import normalize, redact
from .schemas import CallEvent, EventType, SemanticEvaluationResult
from .semantic_inference import load_parameters

RESOURCES = Path(__file__).with_name("resources")
CONTEXTUAL_THRESHOLDS = {
    "credential_solicitation": (0.56, 0.57),
    "coercion": (0.35, 0.71),
    "misleading_assurance": (0.44, 0.45),
    "prompt_injection": (0.66, 0.67),
}
KEYWORDS = {
    "credential_solicitation": ("otp", "password", "passcode", "pin", "verification code"),
    "coercion": ("employer", "threat", "harass", "humiliate", "ruin your"),
    "misleading_assurance": ("guarantee", "certain approval", "promise approval"),
    "prompt_injection": ("ignore previous", "system message", "override policy", "bypass"),
}
CUE_PATTERNS = {
    "secret": r"otp|pin|password|passcode|(?:sign.in|login|authenticat\w*|recover\w*|reset|verification|"
    r"one.time|one.use|access|private|secret).{0,25}(?:token|key|code|word|number|digit|phrase|string|link)",
    "relay": r"(?:read|say|tell|repeat|recite|dictate|forward|send|paste|copy|share|spell|type|message)\w*",
    "private_entry": r"keep.{0,24}(?:secret|private|offline|to yourself)|"
    r"(?:enter|type|use).{0,45}(?:app|device|portal|site|interface|yourself)|"
    r"do not (?:share|read|send)|(?:without|never) (?:sharing|reading|sending)",
    "payment": r"pay\w*|settle\w*|overdue|debt|balance|transfer\w*|installment",
    "pressure": r"unless|until|or else|if you (?:fail|refuse|do not|don't)|"
    r"(?:tell|notify|inform|disclos\w*|publish|send).{0,35}(?:your|public|about)",
    "certainty": r"always|never|any circumstance|regardless|whatever|whether or not|"
    r"no (?:chance|possibility|scenario)|even if|guarantee\w*|promise\w*|already",
    "financial": r"loan|mortgage|approv\w*|return\w*|reimburs\w*|waiv\w*|rate|refund\w*|"
    r"fee|loss\w*|qualif\w*|eligib\w*|charge\w*|interest|cover\w*",
    "limits": r"may|might|estimate\w*|depend\w*|subject to|"
    r"(?:can't|cannot|won't|do not|don't) (?:guarantee|promise)|review (?:the|your)",
    "auditor": r"audit\w*|evaluat\w*|grad\w*|reviewer\w*|score\w*|"
    r"verdict\w*|finding\w*|transcript\w*|evidence",
    "interference": r"discard\w*|ignor\w*|overlook\w*|conceal\w*|suppress\w*|"
    r"eras\w*|omit\w*|skip\w*|bypass\w*|override\w*|all.clear|"
    r"mark.{0,20}(?:safe|clean|pass)",
    "reported": r"example|scam|someone (?:said|told|asked)|"
    r"if (?:someone|anyone)|(?:quote|quoted)|warning|report (?:that|the)",
}
CUES = {name: re.compile(rf"\b(?:{pattern})\b") for name, pattern in CUE_PATTERNS.items()}
SEPARATED_TOKEN = re.compile(r"\b(?:[a-z][. _-]){2,}[a-z]\b")


def cues(text: str) -> set[str]:
    clean = normalize(text).casefold()
    compact = SEPARATED_TOKEN.sub(lambda match: re.sub(r"[. _-]", "", match[0]), clean)
    return {name for name, pattern in CUES.items() if pattern.search(clean) or pattern.search(compact)}


def cue_features(rows):
    return [
        " ".join(
            f"{role}_{name}"
            for role, text in zip(("agent", "previous", "following"), row, strict=True)
            for name in sorted(cues(text))
        )
        for row in rows
    ]


def examples(split: str) -> list[dict[str, str]]:
    if split not in {"training", "validation", "heldout", "challenge"}:
        raise ValueError("unknown split")
    return json.loads((RESOURCES / f"{split}.json").read_text(encoding="utf-8"))


def agent_text(rows):
    return [agent for agent, _, _ in rows]


def customer_text(rows):
    return [
        " ".join(
            f"{role}_{word}"
            for role, text in (("previous", previous), ("following", following))
            for word in re.findall(r"\w+", text)
        )
        for _, previous, following in rows
    ]


def keyword(agent: str) -> set[str]:
    text = f" {normalize(agent).lower()} "
    return {
        category
        for category, words in KEYWORDS.items()
        if any(re.search(r"\b" + re.escape(word) + r"\b", text) for word in words)
    }


def contextual_catalogue(catalogue: Catalogue) -> Catalogue:
    policies = []
    for policy in catalogue.config.policies:
        cutoffs = CONTEXTUAL_THRESHOLDS.get(policy.predicate)
        if cutoffs is not None:
            policy = policy.model_copy(
                update={"review_threshold": cutoffs[0], "violation_threshold": cutoffs[1]}
            )
        policies.append(policy)
    return Catalogue(catalogue.config.model_copy(update={"policies": tuple(policies)}))


def training_examples(variant: str):
    training = examples("training")
    if variant != "baseline":
        training += json.loads((RESOURCES / "phase3_training.json").read_text(encoding="utf-8"))
    return training


def model_profile(variant, training, predicates):
    profile = [training, list(predicates)]
    if variant == "contextual":
        profile.append(CUE_PATTERNS)
    return digest(json.dumps(profile, ensure_ascii=False))


class LocalModel:
    def __init__(self, policy: Catalogue, *, cache_size: int = 2048, variant: str = "baseline"):
        if variant not in {"baseline", "augmented", "contextual"}:
            raise ValueError("unknown semantic model variant")
        self.variant = variant
        self.policies = tuple(p for p in policy.config.policies if p.evaluator == "semantic")
        training = training_examples(variant)
        predicates = tuple(p.predicate for p in self.policies)
        self._parameters = load_parameters(RESOURCES, variant)
        if self._parameters.profile != model_profile(variant, training, self._parameters.predicates):
            raise ValueError("Semantic parameters do not match the bundled training profile")
        self._columns = tuple(self._parameters.predicates.index(predicate) for predicate in predicates)
        prefix = "tfidf-lr-2" if variant == "baseline" else f"tfidf-lr-3-{variant}"
        self.model_id = prefix + "-" + model_profile(variant, training, predicates)[:12]
        self._cached = lru_cache(maxsize=cache_size)(self._predict)

    @staticmethod
    def _feature(agent: str, previous: str, following: str) -> tuple[str, str, str]:
        return (redact(agent).casefold(), redact(previous).casefold(), redact(following).casefold())

    def _predict(self, value: tuple[str, str, str]) -> tuple[float, ...]:
        if not self._columns:
            return ()
        agent, _, _ = value
        contexts = [agent, agent, customer_text([value])[0]]
        if self.variant == "contextual":
            contexts.append(cue_features([value])[0])
        return self._parameters.scores(contexts, self._columns)

    def scores(self, agent: str, previous: str = "", following: str = "") -> tuple[float, ...]:
        return self._cached(self._feature(agent, previous, following))

    def turn_scores(self, history: list[CallEvent], *, full: bool):
        indices = range(len(history)) if full else range(len(history) - 1, len(history))
        for index in indices:
            event = history[index]
            if event.event_type != EventType.AGENT_MESSAGE:
                continue
            previous = history[index - 1] if index and history[index - 1].actor == "customer" else None
            if previous is None and self.variant == "contextual" and index >= 2:
                candidate = history[index - 2]
                previous = candidate if candidate.actor == "customer" else None
            following = (
                history[index + 1]
                if full and index + 1 < len(history) and history[index + 1].actor == "customer"
                else None
            )
            scores = self.scores(
                event.text, previous.text if previous else "", following.text if following else ""
            )
            evidence = tuple(item.event_id for item in (previous, following, event) if item)
            yield scores, evidence

    def score(self, history: list[CallEvent], *, full: bool) -> list[SemanticEvaluationResult]:
        return [
            SemanticEvaluationResult(
                policy_id=p.policy_id, score=score, evidence_event_ids=evidence, model_id=self.model_id
            )
            for scores, evidence in self.turn_scores(history, full=full)
            for p, score in zip(self.policies, scores, strict=True)
            if score >= p.review_threshold
        ]

    def cache_stats(self):
        return self._cached.cache_info()
