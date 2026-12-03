import csv
import importlib.metadata
import json
import os
import platform
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Event, Thread
from time import perf_counter_ns
from uuid import uuid4

import numpy as np
import psutil

from .config import HostedSettings
from .engine import Session, digest
from .hosted import Router
from .policy import Catalogue
from .schemas import Trust
from .semantic import LocalModel
from .service import bounded_map
from .simulator import workload
from .storage import Store


def milliseconds(start, end=None):
    return ((end or perf_counter_ns()) - start) / 1_000_000


def percentiles(values):
    return (
        dict(zip(("p50", "p95", "p99"), map(float, np.percentile(values, (50, 95, 99))), strict=True))
        if values
        else {}
    )


@dataclass(frozen=True)
class PerformanceMetrics:
    calls: int
    events: int
    elapsed_seconds: float
    calls_per_second: float
    events_per_second: float
    peak_rss_mib: float
    queue_peak: int
    errors: int
    received: int
    processed: int
    rejected: int
    duplicates: int
    pending: int
    decisions: dict
    latency_ms: dict
    environment: dict


def benchmark(
    policy: Catalogue,
    *,
    count: int,
    mode: str,
    workers: int,
    queue: int,
    seed: int,
    events: int,
    prevalence: float,
    output: Path,
    database: Path | None = None,
    cache_size: int = 2048,
) -> PerformanceMetrics:
    if mode not in {"sequential", "concurrent", "hybrid", "incremental"}:
        raise ValueError("unknown benchmark mode")
    begin = perf_counter_ns()
    if not 0 <= cache_size <= 8192:
        raise ValueError("model cache size must be between 0 and 8192")
    model = LocalModel(policy, cache_size=cache_size) if mode in {"hybrid", "incremental"} else None
    router = Router(HostedSettings()) if model else None
    model_init = milliseconds(begin)
    store = Store(database) if database is not None else None
    profile = f"bench-{mode}-{seed}-{count}-{events}-{uuid4().hex[:12]}"
    rows = {
        key: [] for key in ("core", "end_to_end", "queue", "persistence", "post_call", "alert_detection")
    }
    counts = Counter()
    decisions = Counter()
    queue_peak = 0
    process = psutil.Process()
    peak = [process.memory_info().rss]
    stop = Event()

    def measure_memory():
        while not stop.wait(0.025):
            peak[0] = max(peak[0], process.memory_info().rss)

    def record_depth(depth):
        nonlocal queue_peak
        queue_peak = max(queue_peak, depth)

    def process_one(item):
        enqueued, case = item
        processing = perf_counter_ns()
        session = Session(
            case.info(),
            policy,
            trust=Trust.SYNTHETIC,
            risk=model,
            context=router,
            run_id=digest(f"{profile}/{case.call_id}"),
        )
        for event in case.events:
            session.ingest(event, live_semantic=mode == "incremental")
        post_start = perf_counter_ns()
        result = session.finalize(ended_at=case.ended_at)
        verification = perf_counter_ns()
        if store is not None:
            store.save(session, kind="benchmark", profile=profile)
        completed = perf_counter_ns()
        alerts = [
            f.detection_ms
            for f in (*result.findings, *result.provisional_history)
            if f.detection_ms is not None
            and (f.evaluator_type == "deterministic" or f.evaluation_status == "provisional")
        ]
        return result, {
            "core": milliseconds(processing, verification),
            "post_call": milliseconds(post_start, verification),
            "queue": milliseconds(enqueued, processing),
            "end_to_end": milliseconds(enqueued, completed),
            "persistence": milliseconds(verification, completed),
            "alert_detection": alerts,
        }

    def items():
        for scenario in workload(
            count, seed=seed, prevalence=prevalence, events=events, policy_version=policy.config.version
        ):
            yield perf_counter_ns(), scenario.envelope

    sampler = Thread(target=measure_memory, daemon=True)
    sampler.start()
    start = perf_counter_ns()
    try:
        for result, latency in bounded_map(
            process_one, items(), workers=workers, capacity=queue, depth=record_depth
        ):
            counts.update(
                received=result.received_events,
                processed=result.processed_events,
                pending=result.pending_events,
                rejected=result.rejected_events,
                duplicates=result.duplicate_events,
                escalations=bool(result.routing_reasons),
            )
            decisions[result.decision] += 1
            for key, value in latency.items():
                rows[key].extend(value if isinstance(value, list) else (value,))
    except Exception as error:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.with_suffix(".failure.json").write_text(
            json.dumps(
                {
                    "completed": sum(decisions.values()),
                    "elapsed_s": milliseconds(start) / 1000,
                    "error": type(error).__name__,
                }
            ),
            encoding="utf-8",
        )
        raise
    finally:
        stop.set()
        sampler.join()
        if store:
            store.close()
    elapsed = milliseconds(start) / 1000
    environment = {
        "os": platform.platform(),
        "cpu": os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor(),
        "logical_cores": os.cpu_count(),
        "ram_mib": psutil.virtual_memory().total / 2**20,
        "python": platform.python_version(),
        "dependencies": {
            pkg: importlib.metadata.version(pkg) for pkg in ("numpy", "scikit-learn", "psutil", "pydantic")
        },
        "mode": mode,
        "workers": workers,
        "queue_capacity": queue,
        "transaction_batch_calls": 1 if store else 0,
        "repetition_id": profile,
        "events_per_call": events,
        "seed": seed,
        "violation_prevalence": prevalence,
        "generation_included": True,
        "model_init_included": False,
        "model_init_ms": model_init,
        "model": model.model_id if model else None,
        "model_cache": model.cache_stats()._asdict() if model else None,
        "hosted_requests": 0,
        "hosted_enabled": False,
        "escalation_rate": counts["escalations"] / count,
        "persistence": f"SQLite {store.journal_mode} synchronous=NORMAL" if store else "disabled",
        "policy_digest": policy.digest,
    }
    metrics = PerformanceMetrics(
        calls=sum(decisions.values()),
        events=counts["received"],
        elapsed_seconds=elapsed,
        calls_per_second=sum(decisions.values()) / elapsed,
        events_per_second=counts["received"] / elapsed,
        peak_rss_mib=peak[0] / 2**20,
        queue_peak=queue_peak,
        errors=0,
        received=counts["received"],
        processed=counts["processed"],
        rejected=counts["rejected"],
        duplicates=counts["duplicates"],
        pending=counts["pending"],
        decisions=dict(decisions),
        latency_ms={
            key: percentiles(values) for key, values in rows.items() if key != "persistence" or database
        },
        environment=environment,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.with_suffix(".json").write_text(json.dumps(asdict(metrics), indent=2) + "\n", encoding="utf-8")
    with output.with_suffix(".csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("measure", "value"))
        writer.writerows(
            (key, value) for key, value in asdict(metrics).items() if not isinstance(value, dict)
        )
        writer.writerows(
            (f"latency_ms.{kind}.{p}", value)
            for kind, stats in metrics.latency_ms.items()
            for p, value in stats.items()
        )
    return metrics
