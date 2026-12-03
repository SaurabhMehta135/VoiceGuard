from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from threading import Lock
from time import monotonic, sleep
from typing import TypeVar

from .engine import CORE_VERSION, ContextEvaluator, RiskEvaluator, Session, digest
from .policy import Catalogue
from .schemas import AuditResult, CallEnvelope, CallEvent, CallInfo, Trust
from .storage import Conflict, Store

T = TypeVar("T")
R = TypeVar("R")


def bounded_map(
    function: Callable[[T], R],
    items: Iterable[T],
    *,
    workers: int,
    capacity: int,
    depth: Callable[[int], None] | None = None,
):
    if not 1 <= workers <= 64 or not workers <= capacity <= 4096:
        raise ValueError("queue capacity must be at least worker count, with both bounded")
    if workers == 1:
        for item in items:
            if depth:
                depth(1)
            yield function(item)
        return
    waiting = deque()
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="voiceguard") as executor:
        for item in items:
            waiting.append(executor.submit(function, item))
            if depth:
                depth(len(waiting))
            if len(waiting) >= capacity:
                yield waiting.popleft().result()
        while waiting:
            yield waiting.popleft().result()


@dataclass
class Active:
    session: Session
    touched: float = field(default_factory=monotonic)
    lock: Lock = field(default_factory=Lock)


class CapacityError(RuntimeError):
    pass


def play(
    auditor,
    envelope: CallEnvelope,
    *,
    delay: float = 0,
    on_event: Callable[[CallEvent, str, AuditResult], None] | None = None,
) -> AuditResult:
    trust = Trust.SYNTHETIC
    auditor.start(envelope.info(), trust=trust)
    for event in envelope.events:
        if delay:
            sleep(delay)
        disposition, result = auditor.ingest(event, trust=trust)
        if on_event is not None:
            on_event(event, disposition, result)
    return auditor.finalize(envelope.call_id, trust=trust, ended_at=envelope.ended_at)


class Auditor:
    @classmethod
    def configured(cls, settings, policy, store, risk, route, *, public_context=None, live=True):
        return cls(
            policy,
            store,
            risk=risk,
            context=route,
            public_context=public_context,
            context_profile=route.profile if route else "structured",
            max_active=settings.max_active,
            timeout=settings.idle_seconds,
            reorder=settings.reorder_window,
            live=live,
        )

    def __init__(
        self,
        policy: Catalogue,
        store: Store,
        *,
        risk: RiskEvaluator | None = None,
        context: ContextEvaluator | None = None,
        public_context: ContextEvaluator | None = None,
        context_profile: str = "offline",
        max_active: int = 128,
        timeout: float = 180,
        reorder: int = 16,
        live: bool = True,
    ):
        self.policy, self.store, self.risk, self.context = policy, store, risk, context
        self.public_context = public_context
        self.context_profile = context_profile
        self.evaluator_version = (
            f"{CORE_VERSION}/{risk.model_id if risk else 'structured'}/{context_profile}/window-{reorder}"
        )
        self.profile = digest(f"{policy.digest}/{self.evaluator_version}")
        self.max_active, self.timeout, self.reorder = max_active, timeout, reorder
        self.active: dict[str, Active] = {}
        self.registry = Lock()
        self.stripes = tuple(Lock() for _ in range(64))
        self.live = live
        if live:
            self.store.claim_live_writer()
            self.store.seal_interrupted()

    def _make(self, info: CallInfo, trust: Trust, *, kind: str, profile: str) -> Session:
        return Session(
            info,
            self.policy,
            trust=trust,
            risk=self.risk,
            reorder=self.reorder,
            context=self.context if trust == Trust.SYNTHETIC else self.public_context,
            run_id=digest(f"{kind}:{profile}:{info.call_id}"),
            evaluator_version=self.evaluator_version,
        )

    def audit(self, envelope: CallEnvelope, *, trust: Trust = Trust.PUBLIC) -> AuditResult:
        info = envelope.info()
        record = digest(envelope.model_dump_json())
        profile = f"{self.profile}:{trust}"
        lock = self.stripes[hash(info.call_id) % len(self.stripes)]
        with lock:
            previous = self.store.lookup(info.call_id, "replay", profile)
            if previous:
                if record != previous[1]:
                    raise Conflict("Call ID already has different input under this audit profile.")
                return previous[0]
            # A different evaluator or policy may replay a call, but that profile remains pinned.
            session = self._make(info, trust, kind="replay", profile=profile)
            session.replay(envelope)
            return self.store.save(session, kind="replay", profile=profile, input_hash=record)

    def start(self, info: CallInfo, *, trust: Trust = Trust.PUBLIC) -> AuditResult:
        if not self.live:
            raise Conflict("This auditor is configured for replay.")
        with self.registry:
            if info.call_id in self.active:
                entry = self.active[info.call_id]
            else:
                if self.store.get(info.call_id, kind="live") is not None:
                    raise Conflict("A live run already owns this call ID.")
                if len(self.active) >= self.max_active:
                    raise CapacityError("Active-call capacity reached.")
                session = self._make(info, trust, kind="live", profile="live")
                result = self.store.save(
                    session, kind="live", profile="live", input_hash=str(trust), new_event_ids=()
                )
                self.active[info.call_id] = Active(session)
                return result
        with entry.lock:
            if entry.session.info != info or entry.session.trust != trust:
                raise Conflict("Call start metadata conflicts with the active run.")
            return entry.session.result()

    @staticmethod
    def _copy(session: Session) -> Session:
        return deepcopy(
            session,
            {
                id(session.risk): session.risk,
                id(session.context): session.context,
                id(session.policy): session.policy,
            },
        )

    def _active_entry(self, call_id: str) -> Active | None:
        if not self.live:
            raise Conflict("This auditor is configured for replay.")
        with self.registry:
            return self.active.get(call_id)

    def ingest(self, event: CallEvent, *, trust: Trust = Trust.PUBLIC) -> tuple[str, AuditResult]:
        entry = self._active_entry(event.call_id)
        if entry is None:
            previous = self.store.lookup(event.call_id, "live", "live")
            if previous is None:
                raise KeyError(event.call_id)
            # Source strings cannot confer access to the server-owned demo stream.
            if previous[1] != str(trust):
                raise Conflict("Producer cannot write to this call.")
            return self.store.after_close(event)
        with entry.lock:
            if entry.session.trust != trust:
                raise Conflict("Producer cannot write to this call.")
            if entry.session.finalized:
                return self.store.after_close(event)
            candidate = self._copy(entry.session)
            disposition = candidate.ingest(event)
            new_ids = (event.event_id,) if disposition in {"buffered", "processed"} else ()
            removed_ids = tuple(
                pending.event.event_id
                for pending in entry.session.pending.values()
                if pending.event.event_id not in candidate.by_id
            )
            result = self.store.save(
                candidate, kind="live", profile="live", new_event_ids=new_ids, removed_event_ids=removed_ids
            )
            entry.session = candidate
            if new_ids:
                entry.touched = monotonic()
            return disposition, result

    def _finish(
        self, entry: Active, *, reason: str | None = None, ended_at: datetime | None = None
    ) -> AuditResult:
        candidate = self._copy(entry.session)
        candidate.finalize(reason=reason, ended_at=ended_at)
        result = self.store.save(candidate, kind="live", profile="live", new_event_ids=())
        entry.session = candidate
        with self.registry:
            self.active.pop(result.call.call_id, None)
        return result

    def finalize(
        self, call_id: str, *, trust: Trust = Trust.PUBLIC, ended_at: datetime | None = None
    ) -> AuditResult:
        entry = self._active_entry(call_id)
        if entry is None:
            previous = self.store.lookup(call_id, "live", "live")
            if previous is not None:
                if previous[1] != str(trust):
                    raise Conflict("Producer cannot finalize this call.")
                return previous[0]
            raise KeyError(call_id)
        with entry.lock:
            if entry.session.trust != trust:
                raise Conflict("Producer cannot finalize this call.")
            if entry.session.finalized:
                return entry.session.result()
            return self._finish(entry, ended_at=ended_at)

    def expire(self, *, shutdown: bool = False) -> int:
        with self.registry:
            entries = tuple(self.active.values())
        count = 0
        for entry in entries:
            if not entry.lock.acquire(blocking=shutdown):
                continue
            try:
                if not entry.session.finalized and (
                    shutdown or monotonic() - entry.touched >= self.timeout
                ):
                    self._finish(
                        entry, reason="Live audit shutdown." if shutdown else "Live audit idle timeout."
                    )
                    count += 1
            finally:
                entry.lock.release()
        return count
