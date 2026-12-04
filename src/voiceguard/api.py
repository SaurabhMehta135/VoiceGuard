import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated
from uuid import uuid4

import anyio
from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import HostedSettings, Settings
from .hosted import Router
from .schemas import AuditResult, CallEnvelope, CallEvent, CallInfo, Decision, Id, Model
from .service import Auditor, CapacityError, bounded_map, play
from .simulator import CASE_NAMES, generate
from .storage import Conflict, Store

LOGGER = logging.getLogger(__name__)
BODY_LIMIT = 2_000_000


class DemoRequest(Model):
    family: str = Field(default="revoked", max_length=32)
    calls: int = Field(default=1, ge=1, le=4)
    delay: float = Field(default=0.35, ge=0.05, le=2)


class BoundedBodies:
    def __init__(self, app):
        self.app = app
        self.slots = anyio.CapacityLimiter(8)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        try:
            self.slots.acquire_nowait()
        except anyio.WouldBlock:
            await JSONResponse({"error": "request_capacity"}, 503)(scope, receive, send)
            return
        try:
            headers = dict(scope["headers"])
            origin, host = headers.get(b"origin"), headers.get(b"host", b"")
            if origin and origin not in (b"http://" + host, b"https://" + host):
                await JSONResponse({"error": "origin_not_allowed"}, 403)(scope, receive, send)
                return
            buffered = bytearray()
            with anyio.move_on_after(10) as timeout:
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body = message.get("body", b"")
                    if len(buffered) + len(body) > BODY_LIMIT:
                        await JSONResponse({"error": "body_too_large"}, 413)(scope, receive, send)
                        return
                    buffered.extend(body)
                    if not message.get("more_body", False):
                        break
            if timeout.cancel_called:
                await JSONResponse({"error": "body_timeout"}, 408)(scope, receive, send)
                return
            restored = False

            async def read():
                nonlocal restored
                if restored:
                    return await receive()
                restored = True
                return {"type": "http.request", "body": bytes(buffered), "more_body": False}

            await self.app(scope, read, send)
        finally:
            self.slots.release()


def create_app(settings: Settings, policy, risk, route: Router) -> FastAPI:
    store = Store(settings.database_path)
    try:
        auditor = Auditor.configured(
            settings, policy, store, risk, route, public_context=Router(HostedSettings())
        )
    except Exception:
        store.close()
        raise
    demos = ThreadPoolExecutor(max_workers=4, thread_name_prefix="demo")
    demo_slots = BoundedSemaphore(4)

    async def sweeper():
        while True:
            await asyncio.sleep(min(5, settings.idle_seconds))
            try:
                count = await anyio.to_thread.run_sync(auditor.expire)
                if count:
                    LOGGER.info("audit_expiration calls=%d", count)
            except Exception as exc:
                store.error("live", "expiration_failed")
                LOGGER.error("audit_expiration status=failed type=%s", type(exc).__name__)

    @asynccontextmanager
    async def lifespan(_):
        cleanup = asyncio.create_task(sweeper())
        try:
            yield
        finally:
            cleanup.cancel()
            await asyncio.gather(cleanup, return_exceptions=True)
            await anyio.to_thread.run_sync(demos.shutdown)
            await anyio.to_thread.run_sync(lambda: auditor.expire(shutdown=True))
            store.close()

    app = FastAPI(title="VoiceGuard", version="1.0.0", lifespan=lifespan)
    app.add_middleware(BoundedBodies)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.exception_handler(RequestValidationError)
    async def invalid(_request, exc):
        await anyio.to_thread.run_sync(lambda: store.error("api", "validation_error"))
        return JSONResponse(
            {"error": "validation_error", "types": [item["type"] for item in exc.errors()]}, 422
        )

    @app.exception_handler(Conflict)
    async def conflict(_request, exc):
        return JSONResponse({"error": "conflict", "detail": str(exc)}, 409)

    @app.exception_handler(CapacityError)
    async def capacity(_request, exc):
        return JSONResponse({"error": "active_capacity", "detail": str(exc)}, 503)

    @app.exception_handler(KeyError)
    async def unknown(_request, _exc):
        return JSONResponse({"error": "unknown_call"}, 404)

    @app.exception_handler(ValueError)
    async def unsuitable(_request, _exc):
        return JSONResponse({"error": "unsupported_input"}, 422)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        return {
            "status": "ready",
            "model": risk.model_id if risk else None,
            "journal_mode": store.journal_mode,
        }

    @app.post("/v1/calls/start", response_model=AuditResult)
    def start(info: CallInfo):
        return auditor.start(info)

    @app.post("/v1/events")
    def event(event_data: CallEvent):
        disposition, result = auditor.ingest(event_data)
        LOGGER.debug(
            "event call=%s event=%s disposition=%s", event_data.call_id, event_data.event_id, disposition
        )
        body = {"disposition": disposition, "audit": result.model_dump(mode="json")}
        return JSONResponse(body, 409) if disposition == "rejected" else body

    @app.post("/v1/calls/{call_id}/finalize", response_model=AuditResult)
    def finalize(call_id: Id):
        result = auditor.finalize(call_id)
        LOGGER.info("audit_finalized call=%s decision=%s", call_id, result.decision)
        return result

    @app.post("/v1/audit", response_model=AuditResult)
    def audit(envelope: CallEnvelope):
        return auditor.audit(envelope)

    @app.post("/v1/audit/batch")
    def batch(envelopes: Annotated[list[CallEnvelope], Field(min_length=1, max_length=64)]):
        if len(envelopes) > settings.batch_size:
            raise HTTPException(413, "Configured batch limit exceeded.")

        def item(envelope):
            try:
                return {"result": auditor.audit(envelope)}
            except (Conflict, ValueError) as exc:
                return {"call_id": envelope.call_id, "error": type(exc).__name__}

        return {
            "items": list(
                bounded_map(item, envelopes, workers=settings.workers, capacity=settings.queue_capacity)
            )
        }

    @app.get("/v1/calls")
    def calls(limit: Annotated[int, Query(ge=1, le=100)] = 20, decision: Decision | None = None):
        return [
            {
                "call_id": row.call.call_id,
                "run_id": row.run_id,
                "decision": row.decision,
                "lifecycle": row.lifecycle,
                "finalized": row.finalized,
                "events": row.processed_events,
                "finding_count": len(row.findings),
                "started_at": row.call.started_at,
            }
            for row in store.recent(limit, decision=decision)
        ]

    @app.get("/v1/calls/{call_id}")
    def detail(call_id: Id):
        current = store.detail(call_id)
        if current is None:
            raise KeyError(call_id)
        result, events = current
        return {"audit": result, "events": events}

    @app.get("/v1/calls/{call_id}/findings")
    def findings(call_id: Id):
        result = store.get(call_id)
        if not result:
            raise KeyError(call_id)
        return {"findings": result.findings, "provisional_history": result.provisional_history}

    @app.get("/v1/runs/{run_id}")
    def run(run_id: Id):
        current = store.run_detail(run_id)
        if current is None:
            raise HTTPException(404, "Unknown audit run.")
        result, events = current
        return {"audit": result, "events": events}

    @app.get("/v1/metrics")
    @app.get("/v1/reports/summary")
    def metrics():
        return store.metrics()

    @app.get("/v1/reports/experiments")
    def experiments():
        root = Path("reports")
        evaluation = None
        retrospective = None
        performance = []
        try:
            report = json.loads((root / "evaluation/evaluation.json").read_text(encoding="utf-8"))
            language = report["language"]
            evaluation = {
                "keyword": language["keyword"]["overall"],
                "local": language["local"]["overall"],
                "deferred": language["review_count"],
                "misses": language["category_misses"],
            }
        except (OSError, ValueError, KeyError):
            pass
        try:
            report = json.loads((root / "evaluation/phase6-retrospective.json").read_text(encoding="utf-8"))
            cohort, comparisons = report["cohort_counts"], report["comparisons"]
            retrospective = {
                "ambiguous": cohort["ambiguous"],
                "baseline": comparisons["baseline"]["strict"],
                "contextual": comparisons["contextual"]["strict"],
            }
        except (OSError, ValueError, KeyError):
            pass
        for name in (
            "10000-structured-sequential",
            "10000-structured-concurrent",
            "1000-incremental",
            "10000-hybrid-sqlite",
            "1000-hybrid-uncached",
            "100000-hybrid",
        ):
            try:
                report = json.loads((root / "performance" / f"{name}.json").read_text(encoding="utf-8"))
                performance.append(
                    {
                        "name": name,
                        "calls": report["calls"],
                        "events_per_second": report["events_per_second"],
                        "p95_ms": report["latency_ms"]["end_to_end"]["p95"],
                        "peak_rss_mib": report["peak_rss_mib"],
                    }
                )
            except (OSError, ValueError, KeyError):
                continue
        return {"evaluation": evaluation, "retrospective": retrospective, "performance": performance}

    @app.get("/v1/policies")
    def policies():
        return policy.config

    @app.get("/v1/alerts")
    def alerts(
        after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
    ):
        return store.alerts(after, limit)

    @app.post("/v1/demo", status_code=202)
    def demo(body: DemoRequest):
        if body.family not in CASE_NAMES:
            raise HTTPException(422, "Unknown simulator scenario.")
        prefix = "demo-" + uuid4().hex[:8]
        cases = [
            generate(
                index, family=body.family, namespace=prefix, policy_version=policy.config.version
            ).envelope
            for index in range(body.calls)
        ]
        acquired = 0
        for _ in cases:
            if not demo_slots.acquire(blocking=False):
                for _ in range(acquired):
                    demo_slots.release()
                raise HTTPException(503, "Demo workers are busy.")
            acquired += 1

        def run(case):
            try:
                play(auditor, case, delay=body.delay)
            except Exception as exc:
                store.error("demo", type(exc).__name__)
                LOGGER.error("demo call=%s status=failed type=%s", case.call_id, type(exc).__name__)
            finally:
                demo_slots.release()

        for case in cases:
            demos.submit(run, case)
        return {"call_ids": [case.call_id for case in cases]}

    app.mount(
        "/", StaticFiles(directory=Path(__file__).with_name("dashboard"), html=True), name="dashboard"
    )
    return app
