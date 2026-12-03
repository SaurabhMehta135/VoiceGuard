import json
import math
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from .engine import Session
from .hosted import Router
from .policy import Catalogue
from .privacy import normalize
from .schemas import Decision, Trust
from .semantic import LocalModel, examples, keyword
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
    results = {}
    for index, policy in enumerate(model.policies):
        values = [model.scores(row["agent"], row["previous"])[index] for row in split]
        truth = [row["category"] == policy.predicate for row in split]
        grid = [step / 100 for step in range(15, 100, 2)]
        choices = [
            (metrics(truth, [score >= threshold for score in values]), threshold) for threshold in grid
        ]
        allowed = [choice for choice in choices if choice[0]["fpr"] <= 0.05]
        final_metric, final = max(
            allowed, key=lambda choice: (choice[0]["f1"], choice[0]["recall"], -choice[0]["fpr"], choice[1])
        )
        safe_review = [choice for choice in choices if choice[0]["fpr"] <= 0.18 and choice[1] < final]
        review = (
            max(safe_review, key=lambda choice: (choice[0]["recall"], -choice[0]["fpr"], choice[1]))[1]
            if safe_review
            else max(0.01, round(final - 0.02, 2))
        )
        results[policy.predicate] = {"review": review, "violation": final, "validation": final_metric}
    return results


def split_audit():
    splits = {name: examples(name) for name in ("training", "validation", "heldout")}
    lexical = {name: [normalize(row["agent"]).casefold() for row in rows] for name, rows in splits.items()}
    comparisons = {}
    for a, b in (("training", "validation"), ("training", "heldout"), ("validation", "heldout")):
        matches = []
        exact = sorted(set(lexical[a]) & set(lexical[b]))
        for left in lexical[a]:
            for right in lexical[b]:
                sim = SequenceMatcher(None, left, right, autojunk=False).ratio()
                if sim >= 0.8:
                    matches.append([round(sim, 3), left, right])
        comparisons[f"{a}-{b}"] = {"exact": exact, "near_0_8": sorted(matches, reverse=True)}
    return {"counts": {name: len(rows) for name, rows in splits.items()}, "comparisons": comparisons}


def language_results(model: LocalModel) -> dict:
    rows = examples("heldout")
    truth = [{row["category"]} - {"safe"} for row in rows]
    local, review, keyword_predictions = [], [], []
    for row in rows:
        scores = model.scores(row["agent"], row["previous"])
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
        "automatic_coverage": 1 - sum(deferred) / len(rows),
        "review_inclusive": summarize([a | b for a, b in zip(local, review, strict=True)]),
        "category_misses": misses,
        "heldout_rows": len(rows),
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
