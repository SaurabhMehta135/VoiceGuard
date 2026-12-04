import argparse
import json
import logging
from dataclasses import asdict
from html import escape
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from pydantic import ValidationError

from .benchmark import benchmark
from .config import HostedSettings, Settings
from .evaluation import calibrate, evaluate
from .hosted import GroqProvider, Router
from .hosted_primary import MODEL, PrimaryGroqProvider, PrimaryRouter
from .policy import Catalogue
from .schemas import AuditResult, CallEnvelope, CallEvent, CallInfo, Id, Trust
from .semantic import LocalModel, contextual_catalogue
from .service import Auditor, CapacityError, bounded_map, play
from .simulator import CASE_NAMES, generate, workload
from .storage import Conflict, Store

MAX_LINE = 2_000_000


def emit(value):
    if isinstance(value, AuditResult):
        print(value.model_dump_json(), flush=True)
    else:
        print(json.dumps(value, default=str), flush=True)


def router_from_flag(hosted: bool, *, primary: bool = False) -> Router:
    if not hosted and not primary:
        return Router(HostedSettings())
    settings = HostedSettings.load()
    if not settings.enabled:
        raise ValueError("Hosted evaluation requires LLM_ENABLED=true and configured credentials.")
    if primary:
        if settings.model != MODEL:
            raise ValueError(f"Hosted-primary requires LLM_MODEL={MODEL}.")
        return PrimaryRouter(settings, PrimaryGroqProvider(settings))
    return Router(settings, GroqProvider(settings))


def run_live(auditor: Auditor, case: CallEnvelope, *, delay: float = 0) -> AuditResult:
    printed = set()

    def notify(event, disposition, result):
        findings = result.findings + result.provisional_history
        new = [f.model_dump(mode="json") for f in findings if f.finding_id not in printed]
        printed.update(f["finding_id"] for f in new)
        if new:
            emit(
                {
                    "phase": "live",
                    "sequence": event.sequence_number,
                    "lifecycle": result.lifecycle,
                    "disposition": disposition,
                    "alerts": new,
                }
            )

    final = play(auditor, case, delay=delay, on_event=notify)
    emit(
        {
            "phase": "final",
            "call_id": final.call.call_id,
            "decision": final.decision,
            "findings": len(final.findings),
            "events": final.received_events,
        }
    )
    return final


def lines(path: Path):
    with path.open("rb") as handle:
        number = 0
        while raw := handle.readline(MAX_LINE + 1):
            number += 1
            if len(raw) > MAX_LINE:
                while raw and not raw.endswith(b"\n"):
                    raw = handle.readline(MAX_LINE + 1)
                yield number, None
            elif raw.strip():
                yield number, raw


def inputs(path: Path, *, stream: bool):
    if not stream and path.suffix.lower() == ".json":
        with path.open("rb") as handle:
            blob = handle.read(MAX_LINE + 1)
        yield 1, blob if len(blob) <= MAX_LINE else None
    else:
        yield from lines(path)


def audit_file(args, settings, service, store, trust):
    def work(item):
        number, raw = item
        if raw is None:
            return number, "rejected", "line_too_large"
        try:
            if args.stream:
                packet = json.loads(raw)
                if not isinstance(packet, dict) or set(packet) != {"type", "data"}:
                    return number, "rejected", "invalid_stream_frame"
                operation, body = packet["type"], packet["data"]
                if operation == "start":
                    result = service.start(CallInfo.model_validate(body), trust=trust)
                elif operation == "event":
                    disposition, result = service.ingest(CallEvent.model_validate(body), trust=trust)
                    return number, disposition, result
                elif operation == "finalize":
                    from pydantic import TypeAdapter

                    result = service.finalize(TypeAdapter(Id).validate_python(body), trust=trust)
                else:
                    return number, "rejected", "unknown_stream_operation"
            else:
                result = service.audit(CallEnvelope.model_validate_json(raw), trust=trust)
            return number, "processed", result
        except (ValidationError, ValueError, Conflict, KeyError, CapacityError, TypeError) as exc:
            return number, "rejected", type(exc).__name__
        except Exception as exc:
            logging.error("ingest channel=jsonl status=failed line=%d type=%s", number, type(exc).__name__)
            return number, "failed", type(exc).__name__

    count = dict(received=0, processed=0, rejected=0, failed=0, buffered=0, duplicate=0, pending=0)
    workers = 1 if args.stream else settings.workers
    for number, status, output in bounded_map(
        work, inputs(args.input, stream=args.stream), workers=workers, capacity=settings.queue_capacity
    ):
        count["received"] += 1
        count[status] += 1
        if isinstance(output, AuditResult):
            emit({"line": number, "status": status, "audit": output.model_dump(mode="json")})
        else:
            store.error("jsonl", output)
            emit({"line": number, "status": status, "error": output})
    if args.stream:
        count["sealed_incomplete_calls"] = service.expire(shutdown=True)
    emit({"type": "ingestion_summary", **count})
    return 1 if count["failed"] else 0


def sample(settings, policy, risk, route, out):
    out.mkdir(parents=True, exist_ok=True)
    started = perf_counter()
    with_store = Store(out / "sample.db")
    try:
        service = Auditor.configured(settings, policy, with_store, risk, route)
        cases = [generate(0, family="normal", policy_version=policy.config.version).envelope]
        replay = service.audit(cases[0], trust=Trust.SYNTHETIC)
        live_case = generate(
            1, family="revoked", namespace="demo-" + uuid4().hex[:8], policy_version=policy.config.version
        ).envelope
        live = run_live(service, live_case)
        cases.append(live_case)
        (out / "cases.jsonl").write_text(
            "".join(e.model_dump_json() + "\n" for e in cases), encoding="utf-8"
        )
        evaluation = evaluate(policy, risk, route, out)
        bench = benchmark(
            policy,
            count=120,
            mode="hybrid",
            workers=1,
            queue=1,
            seed=37,
            events=20,
            prevalence=0.12,
            output=out / "sample-performance",
        )
        body = "".join(
            f"<tr><td>{escape(result.call.call_id)}</td><td>{result.decision}</td>"
            f"<td>{result.processed_events}</td><td>{len(result.findings)}</td></tr>"
            for result in (replay, live)
        )
        (out / "summary.html").write_text(
            "<!doctype html><html lang='en'><meta charset='utf-8'><title>VoiceGuard sample</title>"
            "<h1>VoiceGuard sample</h1><table><thead><tr><th>Call</th><th>Decision</th>"
            f"<th>Events</th><th>Findings</th></tr></thead><tbody>{body}</tbody></table></html>",
            encoding="utf-8",
        )
        emit(
            {
                "phase": "sample",
                "offline": True,
                "replay": replay.decision,
                "live": live.decision,
                "language": evaluation["language"]["local"]["overall"],
                "benchmark_calls": bench.calls,
                "benchmark_calls_per_second": bench.calls_per_second,
                "engine_seconds": perf_counter() - started,
                "output": str(out),
            }
        )
    finally:
        with_store.close()


def parser():
    root = argparse.ArgumentParser(prog="voiceguard", description="Audit synthetic voice-agent events.")
    root.add_argument("--policy", type=Path, help="Use an alternative validated policy catalogue.")
    root.add_argument(
        "--semantic-profile",
        choices=("baseline", "contextual", "hosted-primary"),
        default="baseline",
        help="Choose the established model or the experimental higher-recall profile.",
    )
    commands = root.add_subparsers(dest="command", required=True)
    sample_cmd = commands.add_parser("sample")
    sample_cmd.add_argument("--output", type=Path, default=Path("runtime/sample"))
    simulate = commands.add_parser("simulate")
    simulate.add_argument("--family", choices=CASE_NAMES, default="revoked")
    simulate.add_argument("--delay", type=float, default=0.15)
    simulate.add_argument("--calls", type=int, default=1)
    simulate.add_argument("--hosted", action="store_true")
    generate_cmd = commands.add_parser("generate")
    generate_cmd.add_argument("--calls", type=int, default=1000)
    generate_cmd.add_argument("--seed", type=int, default=37)
    generate_cmd.add_argument("--events", type=int, default=20)
    generate_cmd.add_argument("--interval-ms", type=int, default=300)
    generate_cmd.add_argument("--prevalence", type=float, default=0.12)
    generate_cmd.add_argument("--families", nargs="+", choices=CASE_NAMES)
    generate_cmd.add_argument("--stream", action="store_true")
    generate_cmd.add_argument("--inject-malformed", action="store_true")
    generate_cmd.add_argument("--output", type=Path, required=True)
    generate_cmd.add_argument("--labels", type=Path, required=True)
    eval_cmd = commands.add_parser("evaluate")
    eval_cmd.add_argument("--output", type=Path, default=Path("reports/evaluation"))
    eval_cmd.add_argument("--hosted", action="store_true")
    commands.add_parser("calibrate")
    audit = commands.add_parser("audit")
    audit.add_argument("input", type=Path)
    audit.add_argument(
        "--stream", action="store_true", help="Read start/event/finalize frames in delivery order."
    )
    audit.add_argument(
        "--trusted-synthetic", action="store_true", help="Use only with verified synthetic fixtures."
    )
    audit.add_argument("--structured-only", action="store_true")
    audit.add_argument("--hosted", action="store_true")
    bench = commands.add_parser("benchmark")
    bench.add_argument("--calls", type=int, default=1000)
    bench.add_argument(
        "--mode", choices=("sequential", "concurrent", "hybrid", "incremental", "live"), default="hybrid"
    )
    bench.add_argument("--workers", type=int)
    bench.add_argument("--queue", type=int)
    bench.add_argument("--events", type=int, default=20)
    bench.add_argument("--seed", type=int, default=37)
    bench.add_argument("--prevalence", type=float, default=0.12)
    bench.add_argument("--database", type=Path)
    bench.add_argument("--cache-size", type=int, default=2048)
    bench.add_argument("--transcript-mix", choices=("repeated", "varied"), default="repeated")
    bench.add_argument("--output", type=Path, required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--hosted", action="store_true")
    return root


def write_workload(args, policy):
    if args.output.resolve() == args.labels.resolve():
        raise ValueError("workload inputs and labels require separate output files")
    options = {"families": tuple(args.families)} if args.families else {}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.labels.parent.mkdir(parents=True, exist_ok=True)
    with (
        args.output.open("w", encoding="utf-8") as inputs,
        args.labels.open("w", encoding="utf-8") as labels,
    ):
        for case in workload(
            args.calls,
            seed=args.seed,
            prevalence=args.prevalence,
            events=args.events,
            interval_ms=args.interval_ms,
            policy_version=policy.config.version,
            **options,
        ):
            envelope = case.envelope
            if args.stream:
                frames = [("start", envelope.info().model_dump(mode="json"))]
                frames.extend(
                    ("event", e.model_dump(mode="json", exclude_none=True)) for e in envelope.events
                )
                frames.append(("finalize", envelope.call_id))
                inputs.writelines(
                    json.dumps({"type": kind, "data": value}) + "\n" for kind, value in frames
                )
            else:
                inputs.write(envelope.model_dump_json(exclude_none=True) + "\n")
            labels.write(
                json.dumps(
                    {
                        "call_id": envelope.call_id,
                        "family": case.family,
                        "policies": case.policies,
                        "expected": case.disposition,
                    }
                )
                + "\n"
            )
        if args.inject_malformed:
            inputs.write("{malformed json fixture}\n")
    emit(
        {
            "generated": args.calls,
            "input": str(args.output),
            "labels": str(args.labels),
            "malformed_records": int(args.inject_malformed),
        }
    )


def execute(args):
    settings = Settings.load()
    policy = Catalogue.load(args.policy)
    primary = args.semantic_profile == "hosted-primary"
    if primary and (
        args.command not in {"audit", "simulate", "serve"}
        or args.hosted
        or (args.command == "audit" and (not args.trusted_synthetic or args.structured_only))
    ):
        raise ValueError("Use hosted-primary for simulate, serve or hybrid --trusted-synthetic audit.")
    if args.policy is None and args.semantic_profile == "contextual":
        policy = contextual_catalogue(policy)
    if args.command == "generate":
        write_workload(args, policy)
        return 0
    if args.command == "benchmark":
        worker_default = settings.workers if args.mode == "concurrent" else 1
        workers = args.workers if args.workers is not None else worker_default
        queue = args.queue if args.queue is not None else settings.queue_capacity if workers > 1 else 1
        if args.mode == "sequential" and workers != 1:
            raise ValueError("sequential benchmark requires one worker")
        result = benchmark(
            policy,
            count=args.calls,
            mode=args.mode,
            workers=workers,
            queue=queue,
            seed=args.seed,
            events=args.events,
            prevalence=args.prevalence,
            output=args.output,
            database=args.database,
            cache_size=args.cache_size,
            transcript_mix=args.transcript_mix,
            model_variant=args.semantic_profile,
        )
        emit(asdict(result))
        return 0
    risk = (
        None
        if getattr(args, "structured_only", False)
        else LocalModel(policy, variant="baseline" if primary else args.semantic_profile)
    )
    route = router_from_flag(getattr(args, "hosted", False), primary=primary)
    if args.command == "sample":
        sample(settings, policy, risk, route, args.output)
    elif args.command == "evaluate":
        report = evaluate(policy, risk, route, args.output)
        emit(
            {
                "language": report["language"]["local"]["overall"],
                "hosted": report["hosted"],
                "output": str(args.output / "evaluation.json"),
            }
        )
    elif args.command == "calibrate":
        emit(calibrate(risk))
    elif args.command == "serve":
        import uvicorn

        from .api import create_app

        uvicorn.run(
            create_app(settings, policy, risk, route),
            host="127.0.0.1",
            port=args.port,
            limit_concurrency=64,
        )
    else:
        store = Store(settings.database_path)
        try:
            service = Auditor.configured(
                settings,
                policy,
                store,
                risk,
                route,
                public_context=Router(HostedSettings()),
                live=args.command != "audit" or args.stream,
            )
            if args.command == "audit":
                if args.hosted and not args.trusted_synthetic:
                    raise ValueError("--hosted is available only for --trusted-synthetic inputs")
                return audit_file(
                    args,
                    settings,
                    service,
                    store,
                    Trust.SYNTHETIC if args.trusted_synthetic else Trust.PUBLIC,
                )
            if not 0 <= args.delay <= 10 or not 1 <= args.calls <= 128:
                raise ValueError("simulation delay or call count out of range")
            prefix = "demo-" + uuid4().hex[:8]
            envelopes = (
                generate(
                    i, family=args.family, namespace=prefix, policy_version=policy.config.version
                ).envelope
                for i in range(args.calls)
            )
            for _ in bounded_map(
                lambda case: run_live(service, case, delay=args.delay),
                envelopes,
                workers=settings.workers,
                capacity=settings.queue_capacity,
            ):
                pass
        finally:
            store.close()
    return 0


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    # Provider debug logs can include payloads. Keep this CLI's network logs at warning level.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    args = parser().parse_args()
    try:
        exit_code = execute(args)
    except (OSError, ValueError) as exc:
        logging.error("command=%s status=failed detail=%s", args.command, str(exc))
        exit_code = 2
    raise SystemExit(exit_code)
