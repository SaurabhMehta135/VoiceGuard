"""Reproduce the optional Phase 5 offline NLI experiment."""

import argparse
import platform
from collections import Counter
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import psutil
from pydantic import TypeAdapter

from .benchmark import percentiles
from .engine import digest
from .nli import HYPOTHESES, LABELS, MAX_TOKENS, MODELS, CpuNli, windows
from .phase3 import file_digest, load_split, paired_changes, read_json, summarize, write_json
from .phase3_data import envelope
from .phase4 import CandidateCase, frozen_profiles, local_profiles, prediction, replay, semantic_policy_ids
from .privacy import normalize
from .schemas import Decision
from .semantic import RESOURCES, LocalModel, cues, examples
from .simulator import CASE_NAMES, generate

DATA = Path("data/evaluation")
MODEL_ROOT = Path("runtime/phase5-models")
FREEZE = DATA / "phase5-freeze.json"
# Predeclared validation grid. The contradiction cutoff only marks opposition to a policy hypothesis.
SETTINGS = ((0.25, 0.45, 0.75), (0.35, 0.60, 0.75), (0.45, 0.75, 0.85))
REVIEW = Decision.REVIEW_REQUIRED.value


@dataclass(frozen=True)
class FindingWindow:
    policy_id: str
    evidence: tuple[str, ...]
    scores: tuple[tuple[float, ...] | None, ...]


def hypotheses_for(policy):
    return [
        (item.policy_id, HYPOTHESES[item.predicate])
        for item in policy.config.policies
        if item.evaluator == "semantic"
    ]


def infer(predict, history, hypotheses, radius):
    contexts = list(windows(history, radius))
    pairs = [(window.premise, text) for window in contexts for _, texts in hypotheses for text in texts]
    outputs = predict(pairs)
    if len(outputs) != len(pairs):
        raise ValueError("NLI output count differs from the submitted premise pairs.")
    scores = iter(outputs)
    return [
        FindingWindow(
            policy_id,
            window.evidence,
            tuple(None if (score := next(scores)) is None else tuple(map(float, score)) for _ in texts),
        )
        for window in contexts
        for policy_id, texts in hypotheses
    ]


def decide(rows, thresholds):
    review_at, violate_at, contradict_at = thresholds
    violations, reviews = set(), set()
    disputed = set()
    if not rows:
        return (violations, True, reviews), disputed
    for row in rows:
        if any(score is None for score in row.scores):
            reviews.add(row.policy_id)
            continue
        entailment, contradiction, neutral = row.scores[0]
        if entailment >= violate_at and all(score[0] >= violate_at for score in row.scores):
            violations.add(row.policy_id)
        elif entailment >= review_at:
            reviews.add(row.policy_id)
        elif contradiction >= contradict_at and contradiction > neutral:
            disputed.add((row.policy_id, row.evidence[-1]))
    return (violations, bool(reviews), reviews - violations), disputed


def route(case, history, local):
    if local[0] or local[1]:
        return "local_signal"
    if sum(event.actor == "customer" for event in history) >= 2:
        return "multiple_customer_turns"
    if any(cues(event.text) & {"reported", "private_entry", "secret", "interference"} for event in history):
        return "language_cue"
    if int(digest(case)[:8], 16) % 10 == 0:
        return "quality_sample"
    return "skip"


def combine(local, advanced, disputed, strategy):
    if strategy == "additive":
        violations = local[0] | advanced[0]
        return violations, local[1] or advanced[1], local[2] | advanced[2]
    anchors = local[3]
    conflicting = {policy for policy, _ in anchors & disputed}
    supported = {policy for policy, _ in anchors - disputed}
    violations = supported | advanced[0]
    return violations, local[1] or advanced[1] or bool(conflicting), local[2] | advanced[2] | conflicting


def decision(result):
    return "VIOLATION" if result[0] else REVIEW if result[1] else "PASS"


def load_cases(path, labels_path):
    cases = TypeAdapter(list[CandidateCase]).validate_json(path.read_bytes())
    labels = read_json(labels_path)
    if len(cases) != len(labels) or {case.id for case in cases} != labels.keys():
        raise ValueError("Experiment labels must match the case IDs exactly.")
    for item in labels.values():
        if item["expected"] not in {"PASS", "VIOLATION", REVIEW}:
            raise ValueError("Experiment label must specify a final decision.")
    return cases, labels


def leakage(path):
    def normalize_rows(rows):
        return {normalize(text).casefold() for text in rows if text}

    subjects = normalize_rows(text for row in read_json(path) for _, text in row["turns"])
    references = {
        name: normalize_rows(
            row.get(field) for row in examples(name) for field in ("previous", "agent", "following")
        )
        for name in ("training", "validation", "heldout", "challenge")
    }
    references["phase3_training"] = normalize_rows(
        row.get(field)
        for row in read_json(RESOURCES / "phase3_training.json")
        for field in ("previous", "agent", "following")
    )
    for split in ("smoke", "validation", "final"):
        references[f"phase3_{split}"] = normalize_rows(
            text for row in load_split(split) for _, text in row["turns"]
        )
    phase5_validation = DATA / "phase5-validation.json"
    if path.resolve() != phase5_validation.resolve():
        references["phase5_validation"] = normalize_rows(
            text for row in read_json(phase5_validation) for _, text in row["turns"]
        )
    references["simulator"] = normalize_rows(
        event.text
        for seed in range(37, 41)
        for index, family in enumerate(CASE_NAMES)
        for event in generate(index, seed=seed, family=family).envelope.events
    )
    results = {}
    for name, texts in references.items():
        near = []
        for left in sorted(subjects):
            for right in sorted(texts):
                if left == right or min(len(left), len(right)) < 20:
                    continue
                matcher = SequenceMatcher(None, left, right, autojunk=False)
                if matcher.quick_ratio() >= 0.8 and matcher.ratio() >= 0.8:
                    near.append((round(matcher.ratio(), 4), left, right))
        results[name] = {"size": len(texts), "exact": sorted(subjects & texts), "near_0_80": near}
    return {"case_turns": len(subjects), "comparisons": results}


def metrics_for(cases, labels, results, policies):
    available = [index for index, case in enumerate(cases) if labels[case.id]["expected"] != REVIEW]
    truth = [
        {labels[cases[i].id]["policy"]} if labels[cases[i].id]["expected"] == "VIOLATION" else set()
        for i in available
    ]
    return {
        **summarize(truth, [results[i] for i in available], policies),
        "ambiguous_outcomes": dict(
            Counter(
                decision(results[i])
                for i, case in enumerate(cases)
                if labels[case.id]["expected"] == REVIEW
            )
        ),
        "all_case_decisions": dict(Counter(map(decision, results))),
    }


def timed_model(model, histories, hypotheses, radius):
    started = perf_counter()
    rows = infer(model.predict, histories, hypotheses, radius)
    return rows, (perf_counter() - started) * 1000


def measure(
    cases_path,
    labels_path,
    output,
    selected,
    *,
    model_root,
    batch,
    threads,
    radii,
    thresholds,
    include_scores=False,
):
    cases, labels = load_cases(cases_path, labels_path)
    profiles = local_profiles()
    policy = profiles["baseline"][0]
    policies = semantic_policy_ids(policy)
    hypotheses = hypotheses_for(policy)
    calls = [envelope(f"p5-{case.id}", case.turns, policy.config.version) for case in cases]
    histories = [list(call.events[1:-1]) for call in calls]
    local = {}
    report = {
        "cases": len(cases),
        "dataset": {"cases_sha256": file_digest(cases_path), "labels_sha256": file_digest(labels_path)},
        "configuration": {
            "hypotheses": dict(hypotheses),
            "max_tokens": MAX_TOKENS,
            "batch": batch,
            "threads": threads,
            "label_order": LABELS,
            "external_requests": 0,
            "workers": 1,
            "inference_cache": False,
        },
        "environment": {
            "os": platform.platform(),
            "cpu": platform.processor(),
            "python": platform.python_version(),
            "logical_cores": psutil.cpu_count(),
            "ram_mib": psutil.virtual_memory().total / 2**20,
            "dependencies": {
                package: version(package) for package in ("numpy", "onnxruntime", "tokenizers")
            },
        },
        "local": {},
        "nli": {},
    }
    if any(replay(call, policy).decision != Decision.PASS for call in calls):
        raise ValueError("Semantic cohort contains a structured finding.")
    for name, (catalogue, configured) in profiles.items():
        model = LocalModel(catalogue, variant=configured.variant, cache_size=0)
        results, timing = [], []
        for call in calls:
            started = perf_counter()
            audit = replay(call, catalogue, model)
            anchors = {
                (finding.policy_id, finding.evidence_event_ids[-1])
                for finding in audit.findings
                if finding.decision == Decision.VIOLATION
            }
            results.append((*prediction(audit), anchors))
            timing.append((perf_counter() - started) * 1000)
        local[name] = results
        report["local"][name] = {
            **metrics_for(cases, labels, results, policies),
            "model_id": model.model_id,
            "latency_ms": percentiles(timing),
            "cases": {case.id: decision(result) for case, result in zip(cases, results, strict=True)},
        }
    reasons = [
        route(case.id, history, result)
        for case, history, result in zip(cases, histories, local["baseline"], strict=True)
    ]
    report["routing"] = dict(zip((case.id for case in cases), reasons, strict=True))
    for key in selected:
        artifact = MODELS[key]
        process = psutil.Process()
        rss_before = process.memory_info().rss
        started = perf_counter()
        model = CpuNli(model_root / key, artifact, threads=threads, batch_size=batch)
        model_report = {
            "artifact": asdict(artifact),
            "init_ms": (perf_counter() - started) * 1000,
            "rss_before_mib": rss_before / 2**20,
            "rss_loaded_mib": process.memory_info().rss / 2**20,
            "radii": {},
        }
        for radius in radii:
            cpu_before = process.cpu_times()
            wall_before = perf_counter()
            scored = [timed_model(model, history, hypotheses, radius) for history in histories]
            wall_after = perf_counter()
            cpu_after = process.cpu_times()
            rows, latency = zip(*scored, strict=True)
            memory = process.memory_info()
            radius_report = {
                "latency_ms": percentiles(latency),
                "calls_per_second": len(latency) / (sum(latency) / 1000),
                "rss_after_mib": memory.rss / 2**20,
                "process_peak_rss_mib": getattr(memory, "peak_wset", memory.rss) / 2**20,
                "cpu_cores_average": (
                    cpu_after.user + cpu_after.system - cpu_before.user - cpu_before.system
                )
                / (wall_after - wall_before),
                "pair_count": sum(len(row.scores) for rows_for_call in rows for row in rows_for_call),
                "over_limit_pairs": sum(
                    score is None for rows_for_call in rows for row in rows_for_call for score in row.scores
                ),
                "settings": {},
            }
            if include_scores:
                radius_report["scores"] = {
                    case.id: [asdict(row) for row in values]
                    for case, values in zip(cases, rows, strict=True)
                }
            for config in thresholds:
                diagnostics = [decide(row, config) for row in rows]
                results = [result for result, _ in diagnostics]
                strategies = {
                    "standalone": results,
                    "additive": [
                        combine(a, b, dispute, "additive")
                        for a, (b, dispute) in zip(local["baseline"], diagnostics, strict=True)
                    ],
                    "contradiction_review": [
                        combine(a, b, dispute, "review")
                        for a, (b, dispute) in zip(local["baseline"], diagnostics, strict=True)
                    ],
                    "selective": [
                        a if reason == "skip" else combine(a, b, dispute, "review")
                        for a, (b, dispute), reason in zip(
                            local["baseline"], diagnostics, reasons, strict=True
                        )
                    ],
                }
                radius_report["settings"]["/".join(map(str, config))] = {
                    strategy: {
                        **metrics_for(cases, labels, results, policies),
                        "cases": {
                            case.id: decision(result) for case, result in zip(cases, results, strict=True)
                        },
                        "paired_vs_baseline": paired_changes(
                            [
                                labels[case.id]["expected"] == "VIOLATION"
                                for case in cases
                                if labels[case.id]["expected"] != REVIEW
                            ],
                            [
                                row
                                for case, row in zip(cases, local["baseline"], strict=True)
                                if labels[case.id]["expected"] != REVIEW
                            ],
                            [
                                row
                                for case, row in zip(cases, results, strict=True)
                                if labels[case.id]["expected"] != REVIEW
                            ],
                        ),
                    }
                    for strategy, results in strategies.items()
                }
            model_report["radii"][radius] = radius_report
        report["nli"][key] = model_report
        del model
    write_json(output, report)


def main():
    from .nli import prepare

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-root", type=Path, default=MODEL_ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("prepare")
    download.add_argument("model", choices=MODELS, nargs="+")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--input", type=Path, default=DATA / "phase5-validation.json")
    evaluate.add_argument("--labels", type=Path, default=DATA / "phase5-validation-labels.json")
    evaluate.add_argument("--output", type=Path, required=True)
    evaluate.add_argument("--model", choices=MODELS, nargs="+", required=True)
    evaluate.add_argument("--batch", type=int, default=8)
    evaluate.add_argument("--threads", type=int, default=2)
    evaluate.add_argument("--radius", type=int, nargs="+", default=(0, 1, 2))
    evaluate.add_argument("--include-scores", action="store_true")
    final = commands.add_parser("final")
    final.add_argument("--output", type=Path, required=True)
    final.add_argument("--include-scores", action="store_true")
    audit = commands.add_parser("leakage")
    audit.add_argument("--input", type=Path, required=True)
    audit.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        for name in args.model:
            prepare(args.model_root / name, MODELS[name])
    elif args.command == "leakage":
        write_json(args.output, leakage(args.input))
    elif args.command == "final":
        freeze = read_json(FREEZE)
        for path, checksum in freeze["sha256"].items():
            if file_digest(Path(path)) != checksum:
                raise ValueError(f"Frozen Phase 5 source or dataset differs: {path}")
        frozen_profiles()
        config = freeze["configuration"]
        measure(
            DATA / "phase5-final.json",
            DATA / "phase5-final-labels.json",
            args.output,
            config["models"],
            model_root=args.model_root,
            batch=config["batch"],
            threads=config["threads"],
            radii=config["radii"],
            thresholds=[config["thresholds"]],
            include_scores=args.include_scores,
        )
    else:
        measure(
            args.input,
            args.labels,
            args.output,
            args.model,
            model_root=args.model_root,
            batch=args.batch,
            threads=args.threads,
            radii=args.radius,
            thresholds=SETTINGS,
            include_scores=args.include_scores,
        )


if __name__ == "__main__":
    main()
