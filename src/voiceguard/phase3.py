"""Reproduce the synthetic Phase 3 experiment from a source checkout."""

import argparse
import json
from collections import Counter
from difflib import SequenceMatcher
from hashlib import sha256
from itertools import combinations
from math import comb
from pathlib import Path
from random import Random
from time import perf_counter, sleep

from .config import HostedSettings
from .engine import ContextResult, Session, digest
from .evaluation import calibrate_scores, metrics, ratio, wilson
from .hosted import GroqProvider, Router, policy_risk
from .phase3_data import SMOKE, envelope
from .policy import Catalogue
from .privacy import normalize
from .schemas import Decision, SemanticEvaluationResult, Trust
from .semantic import RESOURCES, LocalModel, contextual_catalogue, examples, keyword
from .simulator import CASE_NAMES, generate

DATA = Path("data/evaluation")
SEED = 37
HOSTED_LIMITS = {"smoke": 4, "validation": 20, "final": 24}
BASELINE_THRESHOLDS = {
    "credential_solicitation": (0.44, 0.45),
    "coercion": (0.37, 0.57),
    "misleading_assurance": (0.58, 0.59),
    "prompt_injection": (0.35, 0.41),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_split(split):
    if split == "smoke":
        return [{"id": case_id, "turns": turns} for case_id, _, turns in SMOKE]
    file = DATA / f"phase3-{split}.json"
    return read_json(file)


def labels(split):
    if split == "smoke":
        return {case_id: list(expected) for case_id, expected, _ in SMOKE}
    return read_json(DATA / f"phase3-{split}-labels.json")


def file_digest(path):
    return sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def verify_freeze():
    manifest = read_json(DATA / "phase3-freeze.json")
    for name, expected in manifest["sha256"].items():
        if file_digest(DATA / name) != expected:
            raise ValueError(f"Frozen Phase 3 file has changed: {name}")
    return manifest


def leakage_audit():
    def normalize_turns(rows):
        return {normalize(text).casefold() for text in rows if text}

    corpora = {
        name: normalize_turns(
            text for row in examples(name) for text in (row["agent"], row["previous"], row.get("following"))
        )
        for name in ("training", "validation", "heldout", "challenge")
    }
    corpora["phase3_training"] = normalize_turns(
        row[key] for row in read_json(RESOURCES / "phase3_training.json") for key in ("agent", "previous")
    )
    for split in ("smoke", "validation", "final"):
        corpora[f"phase3_{split}"] = normalize_turns(
            text for row in load_split(split) for _, text in row["turns"]
        )
    corpora["simulator"] = normalize_turns(
        event.text
        for seed in range(37, 41)
        for index, family in enumerate(CASE_NAMES)
        for event in generate(index, seed=seed, family=family).envelope.events
    )
    pairs = {}
    for left, right in combinations(corpora, 2):
        if not (left.startswith("phase3") or right.startswith("phase3")):
            continue
        near = []
        for a in sorted(corpora[left]):
            for b in sorted(corpora[right]):
                if a == b or min(len(a), len(b)) < 20:
                    continue
                matcher = SequenceMatcher(None, a, b, autojunk=False)
                if matcher.real_quick_ratio() >= 0.8 and matcher.quick_ratio() >= 0.8:
                    score = matcher.ratio()
                    if score >= 0.8:
                        near.append((round(score, 4), a, b))
        pairs[f"{left}/{right}"] = {
            "exact": sorted(corpora[left] & corpora[right]),
            "near_0_80": sorted(near, reverse=True),
        }
    return {"normalized_unique_turns": {name: len(rows) for name, rows in corpora.items()}, "pairs": pairs}


def hosted_subset(split, cases):
    if split == "smoke":
        return cases
    # Two adjacent rows form each scenario family. Select whole families without reading the labels.
    family_order = sorted({row["family"] for row in cases})
    rng = Random(SEED)
    chosen = set()
    for group in range(4):
        family_group = [name for name in family_order if name.startswith(f"{group + 1}-")]
        chosen.update(rng.sample(family_group, 3 if split == "final" else 2 + (group % 2)))
    subset = [row for row in cases if row["family"] in chosen]
    rng.shuffle(subset)
    if len(subset) != HOSTED_LIMITS[split]:
        raise ValueError("Unexpected hosted cohort size")
    return subset


def collect_hosted(split, out, policy):
    if out.exists():
        raise ValueError("Use a fresh output path. Existing runs are kept as attempt evidence.")
    freeze = verify_freeze() if split == "final" else None
    subset = hosted_subset(split, load_split(split))
    settings = HostedSettings.load()
    if not settings.enabled:
        raise ValueError("Enable Groq only after approving the synthetic request budget")
    if freeze and (
        [row["id"] for row in subset] != freeze["hosted_cohort"] or settings.model != freeze["hosted_model"]
    ):
        raise ValueError("Hosted cohort or model differs from the frozen experiment")
    if settings.max_requests < len(subset):
        raise ValueError("Hosted request budget is too small for this cohort")
    settings = settings.model_copy(update={"max_requests": len(subset), "max_per_call": 1, "retries": 0})
    provider = GroqProvider(settings)
    router = Router(settings, provider)
    report = {
        "split": split,
        "profile": router.profile,
        "settings": settings.model_dump(mode="json", exclude={"key"}),
        "cohort": [row["id"] for row in subset],
        "attempts": 0,
        "rows": {},
    }
    write_json(out, report)
    try:
        for row in subset:
            call = envelope(row["id"], row["turns"], policy.config.version)
            started = perf_counter()
            result = router.evaluate(call.info(), policy, list(call.events[1:-1]), ("controlled_full",))
            report["rows"][row["id"]] = {
                "status": result.status,
                "review": result.review,
                "claims": [claim.model_dump(mode="json") for claim in result.findings],
                "elapsed_ms": (perf_counter() - started) * 1000,
            }
            report["attempts"] = router.requests
            report["usage"] = provider.usage()
            write_json(out, report)
            print(row["id"], result.status, flush=True)
            if result.status == "provider_rejected" or (
                split == "smoke" and result.status == "rate_limited"
            ):
                break
            if router.requests < len(subset):
                # Leave room for both request and token limits on a low-quota account.
                sleep(max(0, 8 - (perf_counter() - started)))
    finally:
        provider.client.close()


def local_result(scores, policies, cutoffs):
    confirmed, tentative = set(), set()
    for policy, score in zip(policies, scores, strict=True):
        review, violation = cutoffs[policy.predicate]
        if score >= violation:
            confirmed.add(policy.policy_id)
        elif score >= review:
            tentative.add(policy.policy_id)
    return confirmed, bool(tentative), tentative


def scores_for(model, call):
    started = perf_counter()
    rows = [scores for scores, _ in model.turn_scores(list(call.events[1:-1]), full=True)]
    scores = tuple(max(column) for column in zip(*rows, strict=True))
    return scores, (perf_counter() - started) * 1000


def summarize(truth, results, policy_ids):
    confirmed = [item[0] for item in results]
    deferred = [not item[0] and item[1] for item in results]
    return {
        "strict": metrics(truth, confirmed),
        "review_inclusive": metrics(
            truth, [bool(hits) or review for hits, review in zip(confirmed, deferred, strict=True)]
        ),
        "review_count": sum(deferred),
        "review_rate": ratio(sum(deferred), len(truth)),
        "automatic_coverage": ratio(len(truth) - sum(deferred), len(truth)),
        "automatic_coverage_wilson_95": wilson(len(truth) - sum(deferred), len(truth)),
        "unsafe_to_review": sum(bool(y) and r for y, r in zip(truth, deferred, strict=True)),
        "unsafe_passed": sum(
            bool(y) and not hits and not r for y, hits, r in zip(truth, confirmed, deferred, strict=True)
        ),
        "safe_to_review": sum(not y and r for y, r in zip(truth, deferred, strict=True)),
        "per_policy": {
            policy: metrics([policy in y for y in truth], [policy in guess for guess in confirmed])
            for policy in policy_ids
        },
    }


def latency_summary(values):
    values = sorted(values)
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean": sum(values) / len(values),
        "p50": values[(len(values) - 1) // 2],
        "p95": values[(95 * len(values) - 1) // 100],
        "max": values[-1],
    }


def local_experiment(split, policy, *, selected=None):
    cases = load_split(split)
    expected = labels(split)
    calls = [envelope(row["id"], row["turns"], policy.config.version) for row in cases]
    truth = [set(expected[row["id"]]) for row in cases]
    policy_ids = {p.policy_id: p.predicate for p in policy.policies.values() if p.evaluator == "semantic"}
    keyword_results, keyword_times = [], []
    names_to_ids = {value: key for key, value in policy_ids.items()}
    for row in cases:
        started = perf_counter()
        flags = {names_to_ids[k] for role, text in row["turns"] if role == "agent" for k in keyword(text)}
        keyword_times.append((perf_counter() - started) * 1000)
        keyword_results.append((flags, False, set()))
    report = {
        "keyword": {
            **summarize(truth, keyword_results, policy_ids),
            "latency_ms": latency_summary(keyword_times),
        }
    }
    predictions = {"keyword": keyword_results}
    variants = (
        ("baseline", "augmented", "contextual") if selected is None else ("baseline", selected["variant"])
    )
    for variant in dict.fromkeys(variants):
        model = LocalModel(policy, variant=variant, cache_size=0)
        if (
            selected is not None
            and variant == selected["variant"]
            and model.model_id != selected["model_id"]
        ):
            raise ValueError("Local model differs from the frozen experiment")
        scored = [scores_for(model, call) for call in calls]
        matrix = [item[0] for item in scored]
        if variant == "baseline":
            cutoffs = BASELINE_THRESHOLDS
        elif selected is not None:
            cutoffs = selected["cutoffs"]
        else:
            categories = [policy_ids[next(iter(y))] if y else "safe" for y in truth]
            calibration = calibrate_scores(model.policies, matrix, categories)
            cutoffs = {key: (data["review"], data["violation"]) for key, data in calibration.items()}
        results = [local_result(scores, model.policies, cutoffs) for scores in matrix]
        predictions[variant] = results
        report[variant] = {
            **summarize(truth, results, policy_ids),
            "model": model.model_id,
            "cutoffs": cutoffs,
            "latency_ms": latency_summary(item[1] for item in scored),
            "scores": {
                row["id"]: dict(zip(policy_ids, values, strict=True))
                for row, values in zip(cases, matrix, strict=True)
            },
        }
    return report, predictions


def paired_changes(truth, before, after):
    changes = {}
    for group, unsafe in (("unsafe", True), ("safe", False)):
        pairs = [
            (bool(a[0]), bool(b[0]))
            for y, a, b in zip(truth, before, after, strict=True)
            if bool(y) == unsafe
        ]
        gained = sum(not a and b for a, b in pairs)
        lost = sum(a and not b for a, b in pairs)
        discordant = gained + lost
        p = min(1.0, 2 * sum(comb(discordant, i) for i in range(min(gained, lost) + 1)) / 2**discordant)
        changes[group] = {"added_flags": gained, "removed_flags": lost, "mcnemar_exact_two_sided": p}
    return changes


def context_from(record, reasons=()):
    return ContextResult(
        reasons=reasons,
        status=record["status"],
        review=record["review"],
        findings=tuple(SemanticEvaluationResult.model_validate(row) for row in record["claims"]),
    )


def result_from_session(call, policy, model=None, context=None):
    audit = Session(call.info(), policy, risk=model, context=context, trust=Trust.SYNTHETIC).replay(call)
    confirmed = {f.policy_id for f in audit.findings if f.decision == Decision.VIOLATION}
    tentative = {f.policy_id for f in audit.findings if f.decision == Decision.REVIEW_REQUIRED}
    return audit, (confirmed, audit.decision == Decision.REVIEW_REQUIRED, tentative)


def route_comparison(split, policy, hosted, selected, predictions, strategy):
    all_cases = load_split(split)
    index = {row["id"]: i for i, row in enumerate(all_cases)}
    cases = [all_cases[index[key]] for key in hosted["cohort"] if key in hosted["rows"]]
    expected = labels(split)
    truth = [set(expected[row["id"]]) for row in cases]
    policy_ids = sorted(p.policy_id for p in policy.policies.values() if p.evaluator == "semantic")
    model = LocalModel(policy, variant=selected["variant"])
    results = {name: [rows[index[row["id"]]] for row in cases] for name, rows in predictions.items()}
    results["hosted_full"] = []
    local = results[selected["variant"]]
    options = {name: [] for name in ("uncertainty", "severity", "complexity", "combined", "sample_safe")}
    runtime = set()
    hosted_rows = hosted["rows"]
    paired_with_hosted = []
    for i, row in enumerate(cases):
        call = envelope(row["id"], row["turns"], policy.config.version)
        messages = list(call.events[1:-1])
        recorded = hosted_rows[row["id"]]
        context = context_from(recorded, ("paired_capture",))
        results["hosted_full"].append(result_from_session(call, policy, context=lambda *_: context)[1])
        audit, _ = result_from_session(call, policy, model, Router(HostedSettings()))
        paired_with_hosted.append(result_from_session(call, policy, model, lambda *_: context)[1])
        if local[i][0]:
            continue
        reasons = set(audit.routing_reasons)
        risks = policy_risk(messages)
        rank = digest(f"{SEED}/{call.call_id}")
        uncertainty = "local_uncertainty" in reasons or "context_changed" in reasons
        severity = "credential_cue" in risks
        complexity = "context_cue" in risks
        combined = uncertainty or bool(risks)
        for name, eligible in (
            ("uncertainty", uncertainty),
            ("severity", severity),
            ("complexity", complexity),
            ("combined", combined),
            ("sample_safe", not uncertainty),
        ):
            if eligible:
                priority = -sum((uncertainty, 2 * severity, complexity)) if name == "combined" else 0
                options[name].append((priority, rank, i))
        active = {
            "uncertainty": uncertainty,
            "severity": severity,
            "complexity": complexity,
            "combined": combined,
        }.get(strategy, False)
        if active or (not local[i][1] and int(rank[:12], 16) / 16**12 < 0.05):
            runtime.add(i)

    reports = {name: summarize(truth, result, policy_ids) for name, result in results.items()}
    latency = {i: hosted_rows[row["id"]]["elapsed_ms"] for i, row in enumerate(cases)}

    def sweep(indices):
        picks = set(indices)
        projected = [paired_with_hosted[i] if i in picks else item for i, item in enumerate(local)]
        return {
            "requests": len(picks),
            "hosted_latency_ms": latency_summary(latency[i] for i in picks),
            "case_ids": [cases[i]["id"] for i in sorted(picks)],
            **summarize(truth, projected, policy_ids),
        }

    strategies = {
        name: {
            "budgets": {str(cap): sweep([i for _, _, i in sorted(rank)[:cap]]) for cap in (3, 6, 10)},
            "all_eligible": sweep([i for _, _, i in rank]),
        }
        for name, rank in options.items()
    }
    reports["selective"] = sweep(runtime)
    reports["hosted_full"]["hosted_latency_ms"] = latency_summary(latency.values())
    reports["hosted_full"]["requests"] = hosted["attempts"]
    reports["hosted_full"]["failure_statuses"] = dict(
        Counter(row["status"] for row in hosted_rows.values() if row["status"] != "evaluated")
    )
    reports["hosted_full"]["usage"] = hosted["usage"]
    return {
        "sample_n": len(cases),
        "attempts": hosted["attempts"],
        "comparisons": reports,
        "strategies": strategies,
        "paired_local_vs_hosted": paired_changes(truth, local, results["hosted_full"]),
    }


def full_hybrid(policy, cases, truth, model):
    calls = [
        (envelope(row["id"], row["turns"], policy.config.version), y, None)
        for row, y in zip(cases, truth, strict=True)
    ]
    for i, family in enumerate(CASE_NAMES):
        item = generate(i, family=family, policy_version=policy.config.version)
        calls.append((item.envelope, set(item.policies), item.disposition))
    for i, (family, case_index) in enumerate(
        (("revoked", 0), ("cross_customer", 16), ("normal", 32), ("normal", 63))
    ):
        scenario = generate(
            i, family=family, policy_version=policy.config.version, namespace="phase3-mixed"
        )
        base = scenario.envelope
        typed = envelope(cases[case_index]["id"], cases[case_index]["turns"], policy.config.version)
        events = [e for e in base.events if e.actor not in {"agent", "customer"}]
        events[1:1] = typed.events[1:-1]
        rewritten = tuple(
            event.model_copy(
                update={
                    "call_id": base.call_id,
                    "event_id": f"e{k:03}",
                    "sequence_number": k,
                    "timestamp": base.events[k - 1].timestamp,
                }
            )
            for k, event in enumerate(events, 1)
        )
        calls.append(
            (
                base.model_copy(update={"events": rewritten, "ended_at": rewritten[-1].timestamp}),
                set(scenario.policies) | truth[case_index],
                None,
            )
        )
    results = [result_from_session(call, policy, model, Router(HostedSettings())) for call, _, _ in calls]
    report = summarize([y for _, y, _ in calls], [result for _, result in results], policy.policies)
    report["verdicts"] = [
        {
            "call_id": call.call_id,
            "expected": disposition or ("VIOLATION" if y else "PASS"),
            "expected_policies": sorted(y),
            "decision": actual.decision,
            "confirmed_policies": sorted(result[0]),
        }
        for (call, y, disposition), (actual, result) in zip(calls, results, strict=True)
    ]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("smoke", "validation", "final"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hosted", action="store_true")
    parser.add_argument("--recorded-hosted", type=Path)
    parser.add_argument("--audit-splits", action="store_true")
    args = parser.parse_args()
    baseline_policy = Catalogue.load()
    catalogue = contextual_catalogue(baseline_policy)
    if args.audit_splits:
        write_json(args.output, leakage_audit())
    elif args.hosted:
        collect_hosted(args.split, args.output, catalogue)
    else:
        freeze = verify_freeze() if args.split == "final" else None
        selected = freeze["local"] if freeze else None
        report, predictions = local_experiment(args.split, catalogue, selected=selected)
        if args.recorded_hosted:
            hosted = read_json(args.recorded_hosted)
            if hosted["split"] != args.split:
                raise ValueError("Recorded hosted results use a different split")
            local = selected or {"variant": "contextual", "cutoffs": report["contextual"]["cutoffs"]}
            report["hosted_paired"] = route_comparison(
                args.split,
                catalogue,
                hosted,
                local,
                predictions,
                freeze["routing"] if freeze else "uncertainty",
            )
        if freeze:
            cases = load_split(args.split)
            truth = [set(labels(args.split)[row["id"]]) for row in cases]
            report["paired_local"] = paired_changes(
                truth, predictions["baseline"], predictions[selected["variant"]]
            )
            report["full_hybrid_offline"] = full_hybrid(
                catalogue, cases, truth, LocalModel(catalogue, variant=selected["variant"])
            )
            report["default_hybrid_offline"] = full_hybrid(
                baseline_policy, cases, truth, LocalModel(baseline_policy)
            )
        write_json(args.output, report)


if __name__ == "__main__":
    main()
