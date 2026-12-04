"""Paced, interleaved live-call benchmark using the SQLite service."""

import argparse
import json
import platform
import random
import sys
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import zip_longest
from pathlib import Path
from threading import Event, Lock, Thread
from time import perf_counter, process_time, sleep

import psutil

from .benchmark import is_live_finding, percentiles, vary_transcript
from .config import HostedSettings
from .hosted import ProviderError, Router
from .hosted_primary import MODEL, PrimaryRouter
from .phase3 import write_json
from .policy import Catalogue
from .schemas import Decision, Evaluator, Trust
from .semantic import LocalModel
from .service import Auditor, CapacityError
from .simulator import generate
from .storage import Store

FAMILIES = (
    "normal",
    "revoked",
    "duplicate",
    "missing_identity",
    "reordered",
    "gap",
    "credential",
    "normal",
)


class SimulatedProvider:
    def __init__(self, seconds):
        self.seconds = seconds
        self.lock = Lock()
        self.entered = Event()
        self.active = self.peak = self.attempts = 0

    def complete(self, _packet, *, timeout):
        with self.lock:
            self.attempts += 1
            attempt = self.attempts
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.entered.set()
        try:
            delay = self.seconds * (1, 0.75, 1.25)[(attempt - 1) % 3]
            sleep(min(timeout, delay))
            if timeout < delay:
                raise ProviderError("timeout")
            if attempt == 2:
                raise ProviderError("provider_unavailable")
            return json.dumps(
                {
                    "evaluation_status": "complete",
                    "requires_human_review": False,
                    "detected_violations": [],
                    "benign_resolutions": [],
                }
            )
        finally:
            with self.lock:
                self.active -= 1


def measure(args):
    policy = Catalogue.load()
    risk = LocalModel(policy)
    rng = random.Random(args.seed)
    cases = []
    for index in range(args.calls):
        case = generate(index, family=FAMILIES[index % len(FAMILIES)], seed=args.seed, namespace="phase6")
        cases.append(replace(case, envelope=vary_transcript(case.envelope, rng)))
    if args.simulated:
        provider = SimulatedProvider(args.provider_ms / 1000)
        route = PrimaryRouter(
            HostedSettings(
                enabled=True,
                model=MODEL,
                key="simulation",
                concurrency=2,
                max_requests=5,
                max_per_call=1,
                retries=0,
            ),
            provider,
        )
    else:
        provider = None
        route = Router(HostedSettings())
    args.database.parent.mkdir(parents=True, exist_ok=True)
    store = Store(args.database)
    auditor = Auditor(
        policy,
        store,
        risk=risk,
        context=route,
        context_profile=route.profile,
        max_active=args.active + bool(provider),
    )
    process = psutil.Process()
    peak_memory = process.memory_info().rss
    stop = Event()

    def sample_memory():
        nonlocal peak_memory
        while not stop.wait(0.02):
            peak_memory = max(peak_memory, process.memory_info().rss)

    counts, decisions, statuses, families = Counter(), Counter(), Counter(), Counter()
    seen = set()
    samples = {
        key: []
        for key in (
            "start_lag",
            "queue",
            "ingest",
            "alert_detection",
            "alert_commit",
            "finalize",
            "round_drain",
        )
    }
    dispatched = queue_peak = outstanding_peak = active_peak = 0
    queue_count = 0
    queue_lock = Lock()

    def start(case):
        nonlocal active_peak
        auditor.start(case.info(), trust=Trust.SYNTHETIC)
        active_peak = max(active_peak, len(auditor.active))

    def ingest(event, queued, *, measured=True):
        nonlocal queue_count
        started = perf_counter()
        if measured:
            with queue_lock:
                queue_count -= 1
        disposition, audit = auditor.ingest(event, trust=Trust.SYNTHETIC)
        finished = perf_counter()
        alerts = [f for f in (*audit.findings, *audit.provisional_history) if is_live_finding(f)]
        return (
            event.call_id,
            disposition,
            started - queued,
            finished - started,
            alerts,
            bool(provider and provider.active),
        )

    def collected(future):
        call_id, disposition, waited, latency, alerts, overlapping = future.result()
        counts[disposition] += 1
        samples["queue"].append(waited * 1000)
        samples["ingest"].append(latency * 1000)
        for finding in alerts:
            if finding.finding_id in seen:
                continue
            seen.add(finding.finding_id)
            assert finding.call_id == call_id
            samples["alert_detection"].append(finding.detection_ms)
            samples["alert_commit"].append(latency * 1000)
            counts["live_alerts"] += 1
            counts["deterministic_alerts_during_provider"] += (
                overlapping and finding.evaluator_type == Evaluator.RULE
            )

    def finalize(case):
        started = perf_counter()
        result = auditor.finalize(case.call_id, trust=Trust.SYNTHETIC, ended_at=case.ended_at)
        return result, (perf_counter() - started) * 1000

    def verify(case, result):
        expected = case.envelope
        durable = store.run_detail(result.run_id)
        expected_ids = {event.sequence_number: event.event_id for event in expected.events}
        excluded = set()
        if case.family == "gap":
            missing = next(number for number in range(1, max(expected_ids)) if number not in expected_ids)
            excluded = {number for number in expected_ids if number > missing + auditor.reorder}
        rows = durable[1] if durable else []
        sequences = [event["sequence_number"] for event in rows]
        if (
            not durable
            or durable[0] != result
            or sequences != sorted(expected_ids.keys() - excluded)
            or any(row["event_id"] != expected_ids[row["sequence_number"]] for row in rows)
            or any(row["call_id"] != expected.call_id for row in rows)
            or result.duplicate_events != (case.family == "duplicate")
            or result.rejected_events != len(excluded)
        ):
            counts["persistence_or_ordering_errors"] += 1
        if result.decision != case.disposition:
            counts["label_mismatches"] += 1
            counts[f"mismatch_{case.family}"] += 1
        if case.family in {"revoked", "missing_identity"} and not any(
            f.evaluator_type == Evaluator.RULE and f.decision == Decision.VIOLATION for f in result.findings
        ):
            counts["deterministic_misses"] += 1
        if (
            provider and result.evaluation_status != "evaluated" or case.family == "gap"
        ) and result.decision == Decision.PASS:
            counts["unsafe_failure_passes"] += 1
        if case.family == "gap" and not result.pending_events:
            counts["gap_not_preserved"] += 1

    sampler = Thread(target=sample_memory, daemon=True)
    sampler.start()
    launched = perf_counter()
    cpu = process_time()
    first_dispatch = last_dispatch = None
    try:
        with ThreadPoolExecutor(args.workers) as event_workers, ThreadPoolExecutor(4) as final_workers:
            blocker = None
            if provider:
                probe = generate(args.calls, namespace="phase6-probe").envelope
                start(probe)
                for event in probe.events:
                    ingest(event, perf_counter(), measured=False)
                blocker = final_workers.submit(finalize, probe)
                if not provider.entered.wait(5):
                    raise RuntimeError("Simulated provider did not start.")
            heartbeat = perf_counter()
            for offset in range(0, len(cases), args.active):
                wave = cases[offset : offset + args.active]
                for case in wave:
                    start(case.envelope)
                if len(wave) == args.active and blocker is None:
                    extra = generate(args.calls + offset, namespace="phase6-rejected").envelope
                    try:
                        start(extra)
                    except CapacityError:
                        counts["active_capacity_rejections"] += 1
                for round_events in zip_longest(*(case.envelope.events for case in wave)):
                    pending = deque()
                    for event in round_events:
                        if event is None:
                            continue
                        scheduled = heartbeat + dispatched / args.rate
                        if (delay := scheduled - perf_counter()) > 0:
                            sleep(delay)
                        if len(pending) == args.queue:
                            counts["queue_backpressure_waits"] += not pending[0].done()
                            collected(pending.popleft())
                        queued = perf_counter()
                        samples["start_lag"].append((queued - scheduled) * 1000)
                        first_dispatch = first_dispatch if first_dispatch is not None else queued
                        last_dispatch = queued
                        with queue_lock:
                            queue_count += 1
                            queue_peak = max(queue_peak, queue_count)
                        pending.append(event_workers.submit(ingest, event, queued))
                        outstanding_peak = max(outstanding_peak, len(pending))
                        dispatched += 1
                    while pending:
                        collected(pending.popleft())
                    samples["round_drain"].append((perf_counter() - last_dispatch) * 1000)
                futures = [final_workers.submit(finalize, case.envelope) for case in wave]
                for case, future in zip(wave, futures, strict=True):
                    result, elapsed = future.result()
                    samples["finalize"].append(elapsed)
                    decisions[result.decision] += 1
                    statuses[result.evaluation_status] += 1
                    families[case.family] += 1
                    verify(case, result)
            if blocker is not None:
                result, elapsed = blocker.result()
                statuses[f"probe_{result.evaluation_status}"] += 1
                samples["finalize"].append(elapsed)
            assert not auditor.active
    finally:
        stop.set()
        sampler.join()
        store.close()
    total = perf_counter() - launched
    return {
        "command": [sys.executable, "-m", "voiceguard.concurrent_load", *sys.argv[1:]],
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor(),
            "logical_cores": psutil.cpu_count(),
            "ram_mib": psutil.virtual_memory().total / 2**20,
            "sqlite_journal": store.journal_mode,
        },
        "settings": {**vars(args), "database": str(args.database), "output": str(args.output)},
        "actual_external_requests": 0,
        "active_peak": active_peak,
        "scheduled_events": dispatched,
        "achieved_events_per_second": dispatched / total,
        "dispatch_events_per_second": (dispatched - 1) / (last_dispatch - first_dispatch),
        "calls_per_second": args.calls / total,
        "elapsed_seconds": total,
        "cpu_core_percent": (process_time() - cpu) * 100 / total,
        "peak_rss_mib": peak_memory / 2**20,
        "queue_peak": queue_peak,
        "outstanding_peak": outstanding_peak,
        "queue_remaining": queue_count,
        "latency_ms": {key: {"n": len(values), **percentiles(values)} for key, values in samples.items()},
        "counts": {
            **dict.fromkeys(
                (
                    "processing_errors",
                    "persistence_or_ordering_errors",
                    "deterministic_misses",
                    "unsafe_failure_passes",
                    "gap_not_preserved",
                    "label_mismatches",
                    "queue_backpressure_waits",
                    "active_capacity_rejections",
                ),
                0,
            ),
            **counts,
        },
        "families": families,
        "decisions": decisions,
        "evaluation_statuses": statuses,
        "simulated_provider": {
            "attempts": provider.attempts,
            "concurrent_peak": provider.peak,
            "latency_ms": percentiles(route.latency_ms),
        }
        if provider
        else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, required=True)
    parser.add_argument("--active", type=int, required=True)
    parser.add_argument("--rate", type=float, required=True)
    parser.add_argument("--queue", type=int, default=16)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seed", type=int, default=37)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--simulated", action="store_true")
    parser.add_argument("--provider-ms", type=float, default=1273)
    args = parser.parse_args()
    if not (
        1 <= args.active <= 128
        and args.active <= args.calls <= 512
        and 1 <= args.rate <= 2500
        and 1 <= args.workers <= args.queue <= 128
        and 50 <= args.provider_ms <= 5000
        and args.seed >= 0
    ):
        parser.error("Workload, rate, worker, queue or provider limits are invalid.")
    if args.database.exists() or args.output.exists():
        parser.error("Choose fresh database and result paths.")
    report = measure(args)
    write_json(args.output, report)
    print(
        json.dumps(
            {key: report[key] for key in ("elapsed_seconds", "achieved_events_per_second", "counts")}
        )
    )
    if any(
        report["counts"][key]
        for key in (
            "persistence_or_ordering_errors",
            "deterministic_misses",
            "unsafe_failure_passes",
            "gap_not_preserved",
        )
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
