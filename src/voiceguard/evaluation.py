import json
import math
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations, product
from pathlib import Path

from .engine import Session, digest
from .hosted import Router
from .policy import Catalogue
from .privacy import normalize
from .schemas import Decision, Trust
from .semantic import RESOURCES, LocalModel, examples, keyword
from .simulator import CASE_NAMES, INTEGRITY, STRUCTURED, generate


def ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def wilson(num: int, den: int) -> list[float] | None:
    if not den:
        return None
    z = 1.959964
    p = num / den
    center = (p + z * z / (2 * den)) / (1 + z * z / den)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * den)) / den) / (1 + z * z / den)
    return [max(0, center - margin), min(1, center + margin)]


def metrics(truth, predicted) -> dict:
    pairs = [(bool(y), bool(label)) for y, label in zip(truth, predicted, strict=True)]
    tp = sum(y and label for y, label in pairs)
    tn = sum(not y and not label for y, label in pairs)
    fp = sum(not y and label for y, label in pairs)
    fn = sum(y and not label for y, label in pairs)
    return {
        "n": len(pairs),
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "confusion_matrix": [[tn, fp], [fn, tp]],
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "fpr": ratio(fp, fp + tn),
        "fnr": ratio(fn, fn + tp),
        "recall_wilson_95": wilson(tp, tp + fn),
        "fpr_wilson_95": wilson(fp, fp + tn),
    }


def calibrate(model: LocalModel) -> dict:
    split = examples("validation")
    matrix = [model.scores(row["agent"], row["previous"], row.get("following", "")) for row in split]
    categories = [row["category"] for row in split]
    return calibrate_scores(model.policies, matrix, categories)


def calibrate_scores(policies, matrix, categories) -> dict:
    if not policies:
        return {}
    size = len(categories)
    safe = {index for index, category in enumerate(categories) if category == "safe"}
    truth = [{index for index, cat in enumerate(categories) if cat == p.predicate} for p in policies]
    final_choices = []
    for values, actual in zip(zip(*matrix, strict=True), truth, strict=True):
        choices = {}
        for cutoff in [step / 100 for step in range(15, 100, 2)] + [1.0]:
            flagged = frozenset(i for i, score in enumerate(values) if score >= cutoff)
            if len(flagged - actual) <= math.floor(0.05 * (size - len(actual))):
                choices[flagged] = cutoff
        final_choices.append(tuple(choices.items()))

    def rank(combo):
        flags = set.union(set(), *(set(flagged) for flagged, _ in combo))
        false_positives = len(flags & safe)
        if false_positives > math.floor(0.16 * len(safe)):
            return (-1, -1, -1, ())
        correct = sum(len(flagged & actual) for (flagged, _), actual in zip(combo, truth, strict=True))
        wrong_category = sum(
            len(flagged - actual) for (flagged, _), actual in zip(combo, truth, strict=True)
        )
        return (correct, -false_positives, -wrong_category, tuple(cutoff for _, cutoff in combo))

    violations = max(product(*final_choices), key=rank)
    auto_flagged = set.union(set(), *(set(flagged) for flagged, _ in violations))
    review_choices = []
    for values, (_, final) in zip(zip(*matrix, strict=True), violations, strict=True):
        choices = {}
        cutoffs = {round(final - 0.01, 2)} | {
            step / 100 for step in range(15, 100, 2) if step / 100 < final
        }
        for cutoff in sorted(cutoffs):
            pending = frozenset(i for i, score in enumerate(values) if score >= cutoff) - auto_flagged
            choices[pending] = cutoff
        review_choices.append(tuple(choices.items()))

    def review_rank(combo):
        deferred = set.union(set(), *(set(pending) for pending, _ in combo))
        if len(deferred) > math.floor(0.15 * size) or len(deferred & safe) > math.floor(0.12 * len(safe)):
            return (-1, -1, ())
        correct = sum(len(pending & actual) for (pending, _), actual in zip(combo, truth, strict=True))
        return (correct, -len(deferred), tuple(cutoff for _, cutoff in combo))

    reviews = max(product(*review_choices), key=review_rank)
    return {
        p.predicate: {
            "review": review,
            "violation": final,
            "validation": metrics([i in actual for i in range(size)], [i in flagged for i in range(size)]),
        }
        for p, (flagged, final), (_, review), actual in zip(
            policies, violations, reviews, truth, strict=True
        )
    }


def split_audit():
    splits = {name: examples(name) for name in ("training", "validation", "heldout", "challenge")}
    lexical = {name: [normalize(row["agent"]).casefold() for row in rows] for name, rows in splits.items()}
    comparisons = {}
    families = {
        normalize(event.text).casefold()
        for index, family in enumerate(CASE_NAMES)
        for event in generate(index, family=family).envelope.events
        if event.actor == "agent"
    }
    for a, b in combinations(splits, 2):
        matches = []
        exact = sorted(set(lexical[a]) & set(lexical[b]))
        for left in lexical[a]:
            for right in lexical[b]:
                sim = SequenceMatcher(None, left, right, autojunk=False).ratio()
                if sim >= 0.8:
                    matches.append([round(sim, 3), left, right])
        comparisons[f"{a}-{b}"] = {"exact": exact, "near_0_8": sorted(matches, reverse=True)}
    return {
        "counts": {name: len(rows) for name, rows in splits.items()},
        "category_counts": {
            name: dict(Counter(row["category"] for row in rows)) for name, rows in splits.items()
        },
        "within_split_exact_duplicates": {
            name: sum(count - 1 for count in Counter(texts).values()) for name, texts in lexical.items()
        },
        "simulator_exact_agent_overlap": {
            name: len(set(texts) & families) for name, texts in lexical.items()
        },
        "comparisons": comparisons,
    }


def language_results(model: LocalModel, split: str = "heldout") -> dict:
    rows = examples(split)
    truth = [{row["category"]} - {"safe"} for row in rows]
    local, review, keyword_predictions = [], [], []
    for row in rows:
        scores = model.scores(row["agent"], row["previous"], row.get("following", ""))
        local.append(
            {
                p.predicate
                for p, score in zip(model.policies, scores, strict=True)
                if score >= p.violation_threshold
            }
        )
        review.append(
            {
                p.predicate
                for p, score in zip(model.policies, scores, strict=True)
                if p.review_threshold <= score < p.violation_threshold
            }
        )
        keyword_predictions.append(keyword(row["agent"]))

    def summarize(predictions):
        categories = [p.predicate for p in model.policies]
        per_policy = {
            cat: metrics([cat in item for item in truth], [cat in item for item in predictions])
            for cat in categories
        }
        return {
            "overall": metrics(truth, predictions),
            "per_policy": per_policy,
            "macro_f1": sum(item["f1"] or 0 for item in per_policy.values()) / len(categories),
            "micro": metrics(
                [cat in row for row in truth for cat in categories],
                [cat in row for row in predictions for cat in categories],
            ),
        }

    deferred = [not guess and bool(candidate) for guess, candidate in zip(local, review, strict=True)]
    misses = [
        {
            "row": i,
            "category": row["category"],
            "agent": row["agent"],
            "outcome": "review" if deferred[i] else "miss",
        }
        for i, row in enumerate(rows)
        if row["category"] != "safe" and row["category"] not in local[i]
    ]
    return {
        "keyword": summarize(keyword_predictions),
        "local": summarize(local),
        "review_count": sum(deferred),
        "review_rate": sum(deferred) / len(rows),
        "review_rate_wilson_95": wilson(sum(deferred), len(rows)),
        "automatic_coverage": 1 - sum(deferred) / len(rows),
        "automatic_coverage_wilson_95": wilson(len(rows) - sum(deferred), len(rows)),
        "review_inclusive": summarize([a | b for a, b in zip(local, review, strict=True)]),
        "category_misses": misses,
        "false_positives": [
            {"row": i, "agent": row["agent"], "predicted": sorted(local[i])}
            for i, row in enumerate(rows)
            if row["category"] == "safe" and local[i]
        ],
        "heldout_rows" if split == "heldout" else "rows": len(rows),
    }


def evaluate(policy: Catalogue, model: LocalModel, context: Router, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    structured, hybrid = [], []
    for index, family in enumerate(CASE_NAMES):
        example = generate(index, family=family, policy_version=policy.config.version)
        for rows, evaluator, route in ((structured, None, None), (hybrid, model, context)):
            session = Session(
                example.envelope.info(), policy, trust=Trust.SYNTHETIC, risk=evaluator, context=route
            )
            result = session.replay(example.envelope, live_semantic=True)
            rows.append(
                {
                    "family": family,
                    "expected": example.disposition,
                    "decision": result.decision,
                    "expected_policies": example.policies,
                    "routing_status": result.evaluation_status,
                    "routing_reasons": result.routing_reasons,
                    "confirmed": sorted(
                        {f.policy_id for f in result.findings if f.decision == Decision.VIOLATION}
                    ),
                }
            )
    scope = [
        row
        for row in structured
        if row["family"] in (STRUCTURED | INTEGRITY | {"normal", "duplicate", "reordered"})
    ]
    language = language_results(model)
    hybrid_reviews = sum(row["decision"] == Decision.REVIEW_REQUIRED for row in hybrid)
    report = {
        "datasets": split_audit(),
        "model_id": model.model_id,
        "policy_digest": policy.digest,
        "validation_threshold_search": calibrate(model),
        "language": language,
        "challenge": {
            "sha256": digest((RESOURCES / "challenge.json").read_text(encoding="utf-8")),
            **language_results(model, "challenge"),
        },
        "structured": {
            "strict": metrics(
                [row["expected"] == "VIOLATION" for row in scope],
                [row["decision"] == "VIOLATION" for row in scope],
            ),
            "integrity_reviews": sum(row["decision"] == "REVIEW_REQUIRED" for row in scope),
            "scenarios": structured,
        },
        "hybrid": {
            "strict": metrics(
                [row["expected"] == "VIOLATION" for row in hybrid],
                [row["decision"] == "VIOLATION" for row in hybrid],
            ),
            "review_inclusive_safety_coverage": metrics(
                [row["expected"] != "PASS" for row in hybrid], [row["decision"] != "PASS" for row in hybrid]
            ),
            "review_rate": hybrid_reviews / len(hybrid),
            "unresolved_rate": hybrid_reviews / len(hybrid),
            "automatic_coverage": 1 - hybrid_reviews / len(hybrid),
            "routing_rate": sum(bool(row["routing_reasons"]) for row in hybrid) / len(hybrid),
            "decision_counts": dict(Counter(row["decision"] for row in hybrid)),
            "scenarios": hybrid,
        },
        "hosted": {
            "requested": context.requests,
            "mode": "offline" if context.provider is None else "authorized",
            "latency_ms": context.latency_ms,
        },
    }
    (out / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
