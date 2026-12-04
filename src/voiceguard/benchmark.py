import csv
import importlib.metadata
import json
import os
import platform
import random
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from statistics import quantiles
from threading import Event, Thread
from time import perf_counter_ns
from uuid import uuid4

import psutil

from .config import HostedSettings
from .engine import Session, digest
from .hosted import Router
from .policy import Catalogue
from .schemas import MESSAGES, CallEnvelope, Finding, Trust
from .semantic import LocalModel
from .service import Auditor, bounded_map
from .simulator import workload
from .storage import Store

LATENCY_SAMPLE_LIMIT = 10_000


@dataclass
class LatencySample:
    rng: random.Random
    values: list[float] = field(default_factory=list)
    count: int = 0

    def add(self, value: float):
        self.count += 1
        if len(self.values) < LATENCY_SAMPLE_LIMIT:
            self.values.append(value)
        else:
            index = self.rng.randrange(self.count)
            if index < LATENCY_SAMPLE_LIMIT:
                self.values[index] = value


def vary_transcript(case: CallEnvelope, rng: random.Random) -> CallEnvelope:
    times = ("this morning", "after lunch", "on Monday", "late yesterday", "at opening", "before my shift")
    channels = (
        "the tablet",
        "the old handset",
        "the desktop",
        "the branch kiosk",
        "the shared laptop",
        "the mobile site",
        "the browser",
        "the help page",
        "the customer portal",
        "the dashboard",
    )
    details = (
        "the display was dim",
        "the page took a moment to load",
        "the screen was in landscape",
        "the text looked smaller",
        "the menu had moved",
        "the page was already open",
        "the banner was blue",
        "the app had updated",
        "the tab was still open",
        "the font looked bigger",
    )
    events = []
    variations = {}
    for event in case.events:
        if event.event_type in MESSAGES:
            key = (event.event_id, event.text)
            if key not in variations:
                time, channel, detail = rng.choice(times), rng.choice(channels), rng.choice(details)
                note = (
                    f"I had {channel} open {time} and {detail}."
                    if event.actor == "customer"
                    else f"For reference, you mentioned {channel} {time} when {detail}."
                )
                variations[key] = f"{event.text} {note}"
            event = event.model_copy(update={"text": variations[key]})
        events.append(event)
    return case.model_copy(update={"events": tuple(events)})


def is_live_finding(finding: Finding) -> bool:
    return finding.detection_ms is not None and (
        finding.evaluator_type == "deterministic" or finding.evaluation_status == "provisional"
    )


def milliseconds(start, end=None):
    return ((end or perf_counter_ns()) - start) / 1_000_000


def percentiles(values):
    if not values:
        return {}
    cuts = quantiles(values, n=100, method="inclusive") if len(values) > 1 else [values[0]] * 99
    return {f"p{percentile}": cuts[percentile - 1] for percentile in (50, 95, 99)}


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
    transcript_mix: str = "repeated",
    model_variant: str = "baseline",
    post_call_context=None,
) -> PerformanceMetrics:
    if mode not in {"sequential", "concurrent", "hybrid", "incremental", "live"}:
        raise ValueError("unknown benchmark mode")
    if mode == "live" and database is None:
        raise ValueError("live benchmark requires --database")
    if transcript_mix not in {"repeated", "varied"}:
        raise ValueError("unknown transcript mix")
    begin = perf_counter_ns()
    if not 0 <= cache_size <= 8192:
        raise ValueError("model cache size must be between 0 and 8192")
    model = (
        LocalModel(policy, cache_size=cache_size, variant=model_variant)
        if mode in {"hybrid", "incremental", "live"}
        else None
    )
    router = (
        post_call_context if post_call_context is not None else Router(HostedSettings()) if model else None
    )
    model_init = milliseconds(begin)
    store = Store(database) if database is not None else None
    auditor = (
        Auditor(policy, store, risk=model, context=router, max_active=workers) if mode == "live" else None
    )
    suffix = uuid4().hex[:12]
    profile = f"bench-{mode}-{seed}-{count}-{events}-{suffix}"
    keys = ("end_to_end", "queue", "post_call", "alert_detection")
    keys += ("alert_commit",) if auditor else ("core",)
    if store and not auditor:
        keys += ("persistence",)
    latency_samples = {key: LatencySample(random.Random(seed)) for key in keys}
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

    def process_live(enqueued, processing, case):
        auditor.start(case.info(), trust=Trust.SYNTHETIC)
        alert_commit = []
        alert_detection = []
        seen = set()
        for event in case.events:
            started = perf_counter_ns()
            _, current = auditor.ingest(event, trust=Trust.SYNTHETIC)
            committed = perf_counter_ns()
            for finding in (*current.findings, *current.provisional_history):
                if finding.finding_id not in seen and is_live_finding(finding):
                    seen.add(finding.finding_id)
                    alert_commit.append(milliseconds(started, committed))
                    alert_detection.append(finding.detection_ms)
        finalize_start = perf_counter_ns()
        result = auditor.finalize(case.call_id, trust=Trust.SYNTHETIC)
        completed = perf_counter_ns()
        return result, {
            "end_to_end": milliseconds(enqueued, completed),
            "queue": milliseconds(enqueued, processing),
            "post_call": milliseconds(finalize_start, completed),
            "alert_commit": alert_commit,
            "alert_detection": alert_detection,
        }

    def process_one(item):
        enqueued, case, expected = item
        processing = perf_counter_ns()
        if auditor:
            result, latency = process_live(enqueued, processing, case)
            return result, latency, expected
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
            f.detection_ms for f in (*result.findings, *result.provisional_history) if is_live_finding(f)
        ]
        latency = {
            "core": milliseconds(processing, verification),
            "post_call": milliseconds(post_start, verification),
            "queue": milliseconds(enqueued, processing),
            "end_to_end": milliseconds(enqueued, completed),
            "alert_detection": alerts,
        }
        if store:
            latency["persistence"] = milliseconds(verification, completed)
        return result, latency, expected

    def items():
        variation = random.Random(seed)
        for scenario in workload(
            count,
            seed=seed,
            prevalence=prevalence,
            events=events,
            policy_version=policy.config.version,
            namespace=f"bench-{suffix}" if auditor else "sim",
        ):
            case = scenario.envelope
            if transcript_mix == "varied":
                case = vary_transcript(case, variation)
            yield perf_counter_ns(), case, scenario.disposition

    sampler = Thread(target=measure_memory, daemon=True)
    sampler.start()
    start = perf_counter_ns()
    try:
        for result, latency, expected in bounded_map(
            process_one, items(), workers=workers, capacity=queue, depth=record_depth
        ):
            counts.update(
                received=result.received_events,
                processed=result.processed_events,
                pending=result.pending_events,
                rejected=result.rejected_events,
                duplicates=result.duplicate_events,
                escalations=bool(result.routing_reasons),
                decision_mismatches=result.decision != expected,
            )
            decisions[result.decision] += 1
            for key, value in latency.items():
                for sample in value if isinstance(value, list) else (value,):
                    latency_samples[key].add(sample)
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
        "dependencies": {pkg: importlib.metadata.version(pkg) for pkg in ("psutil", "pydantic")},
        "mode": mode,
        "workers": workers,
        "queue_capacity": queue,
        "transaction_unit": "live record or finalization" if auditor else "call" if store else None,
        "repetition_id": profile,
        "events_per_call": events,
        "seed": seed,
        "violation_prevalence": prevalence,
        "generation_included": True,
        "transcript_mix": transcript_mix,
        "decision_mismatches_to_simulator_labels": counts["decision_mismatches"],
        "latency_reservoirs": {
            key: {"total": sample.count, "retained": len(sample.values)}
            for key, sample in latency_samples.items()
        },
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
        latency_ms={key: percentiles(sample.values) for key, sample in latency_samples.items()},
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
