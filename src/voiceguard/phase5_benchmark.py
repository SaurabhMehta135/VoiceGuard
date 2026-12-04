"""Measure experimental NLI alongside the existing SQLite live benchmark."""

import argparse
import sqlite3
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np

from .benchmark import benchmark, percentiles
from .engine import ContextResult
from .nli import MAX_TOKENS, MODELS, CpuNli, NliError, windows
from .phase3 import read_json, write_json
from .phase3_data import envelope
from .phase5 import DATA, MODEL_ROOT, hypotheses_for, infer
from .policy import Catalogue


def micro(model, policy, batch, radius):
    # The same two validation dialogues are reused at every batch size.
    cases = read_json(DATA / "phase5-validation.json")[:2]
    pairs = [
        (window.premise, text)
        for case in cases
        for window in windows(
            list(envelope(case["id"], case["turns"], policy.config.version).events), radius
        )
        for _, hypotheses in hypotheses_for(policy)
        for text in hypotheses
    ]
    variants = {}
    for batch_size in (1, batch):
        model.batch_size = batch_size
        model.predict(pairs)
        timing = []
        for _ in range(12):
            start = perf_counter()
            values = model.predict(pairs)
            timing.append((perf_counter() - start) * 1000)
        variants[batch_size] = (values, percentiles(timing))
    return {
        "pairs": len(pairs),
        "batches": {size: stats for size, (_, stats) in variants.items()},
        "max_absolute_score_difference": np.max(
            np.abs(np.asarray(variants[1][0]) - np.asarray(variants[batch][0]))
        ).item(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--calls", type=int, default=24)
    parser.add_argument("--model", choices=MODELS, default="deberta")
    parser.add_argument("--mix", choices=("varied", "repeated"), default="varied")
    parser.add_argument("--radius", type=int, default=1)
    parser.add_argument("--micro", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.calls <= 250 or args.database.exists():
        parser.error("Use 1–250 calls and a fresh SQLite database path.")

    policy = Catalogue.load()
    hypotheses = hypotheses_for(policy)
    started = perf_counter()
    model = CpuNli(MODEL_ROOT / args.model, MODELS[args.model])
    init_ms = (perf_counter() - started) * 1000
    timings = []
    counts = Counter()

    def probe(info, catalogue, messages, findings, provisional):
        started = perf_counter()
        try:
            rows = infer(model.predict, messages, hypotheses, args.radius)
            pairs = [score for row in rows for score in row.scores]
            counts.update(pairs=len(pairs), over_limit=sum(score is None for score in pairs))
            incomplete = not pairs or any(score is None for score in pairs)
            counts["incomplete"] += incomplete
            return ContextResult(
                status="nli_probe_incomplete" if incomplete else "nli_probe", review=incomplete
            )
        except (NliError, RuntimeError, ValueError):
            counts["errors"] += 1
            return ContextResult(status="nli_probe_failed", review=True)
        finally:
            timings.append((perf_counter() - started) * 1000)

    metrics = benchmark(
        policy,
        count=args.calls,
        mode="live",
        workers=1,
        queue=1,
        seed=37,
        events=20,
        prevalence=0.25,
        output=args.output,
        database=args.database,
        transcript_mix=args.mix,
        post_call_context=probe,
    )
    with sqlite3.connect(args.database) as connection:
        finalized = connection.execute("SELECT COUNT(*) FROM audits WHERE finalized = 1").fetchone()[0]
        pending = connection.execute("SELECT COUNT(*) FROM audits WHERE finalized = 0").fetchone()[0]
        events = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    write_json(
        args.output.with_suffix(".nli.json"),
        {
            "command": f"uv run --project experiments/nli --locked python -m voiceguard.phase5_benchmark "
            f"--calls {args.calls} --model {args.model} --radius {args.radius} --mix {args.mix} "
            f"--database {args.database.as_posix()} --output {args.output.as_posix()}"
            + (" --micro" if args.micro else ""),
            "artifact": model.model_id,
            "advanced_init_ms": init_ms,
            "advanced_latency_ms": percentiles(timings),
            "radius": args.radius,
            "batch": model.batch_size,
            "threads": 2,
            "max_tokens": MAX_TOKENS,
            "mean_pairs_per_call": counts["pairs"] / len(timings),
            "counts": dict(counts),
            "sqlite": {"finalized_calls": finalized, "pending_calls": pending, "events": events},
            "capacity_calls_per_second": metrics.calls_per_second,
            "micro": micro(model, policy, model.batch_size, args.radius) if args.micro else None,
        },
    )


if __name__ == "__main__":
    main()
