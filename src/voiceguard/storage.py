import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

from .engine import LATE_EVENT, REUSED_ID, REUSED_SEQUENCE, Session, fingerprint, integrity_id
from .privacy import redact
from .schemas import AuditResult, CallEvent, Decision, Evaluator, Finding, now

DDL = """
CREATE TABLE IF NOT EXISTS audits (
    run_id TEXT PRIMARY KEY,
    call_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    profile TEXT NOT NULL,
    input_hash TEXT,
    decision TEXT NOT NULL,
    finalized INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    result TEXT NOT NULL,
    UNIQUE (call_id, kind, profile)
);
CREATE INDEX IF NOT EXISTS audits_recent ON audits(updated_at DESC, run_id DESC);
CREATE INDEX IF NOT EXISTS audits_call ON audits(call_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL REFERENCES audits(run_id),
    event_id TEXT NOT NULL,
    sequence_number INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    event TEXT NOT NULL,
    PRIMARY KEY(run_id, event_id),
    UNIQUE(run_id, sequence_number)
);
CREATE TABLE IF NOT EXISTS finding_history (
    cursor INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES audits(run_id),
    finding_id TEXT NOT NULL,
    status TEXT NOT NULL,
    finding TEXT NOT NULL,
    UNIQUE(run_id, finding_id, status)
);
CREATE TABLE IF NOT EXISTS processing_errors (
    cursor INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    channel TEXT NOT NULL,
    code TEXT NOT NULL
);
"""


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path: str | Path):
        self.path = None if str(path) == ":memory:" else Path(path).resolve()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.live_writer = None
        self._live_claimed = False
        self.connection = sqlite3.connect(str(self.path or ":memory:"), check_same_thread=False, timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.journal_mode = self.connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.executescript(DDL)

    @contextmanager
    def transaction(self):
        with self.lock, self.connection:
            yield self.connection

    def close(self) -> None:
        with self.lock:
            self.connection.close()
            if self.live_writer is not None:
                self.live_writer.close()

    def claim_live_writer(self) -> None:
        with self.lock:
            if self._live_claimed:
                raise Conflict("This database already has a live audit writer.")
            if self.path is None:
                self._live_claimed = True
                return
            lock_path = self.path.with_name(self.path.name + ".live-lock")
            handle = lock_path.open("a+b")
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                handle.close()
                raise Conflict("This database already has a live audit writer.") from error
            self.live_writer = handle
            self._live_claimed = True

    def lookup(self, call_id: str, kind: str, profile: str):
        with self.lock:
            row = self.connection.execute(
                "SELECT result, input_hash FROM audits WHERE call_id=? AND kind=? AND profile=?",
                (call_id, kind, profile),
            ).fetchone()
        return (AuditResult.model_validate_json(row["result"]), row["input_hash"]) if row else None

    def _write(self, db, result: AuditResult, kind: str, profile: str, input_hash: str | None):
        db.execute(
            """INSERT INTO audits VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET decision=excluded.decision,
                finalized=excluded.finalized, updated_at=excluded.updated_at, result=excluded.result""",
            (
                result.run_id,
                result.call.call_id,
                kind,
                profile,
                input_hash,
                result.decision,
                int(result.finalized),
                now().isoformat(),
                result.model_dump_json(),
            ),
        )
        db.executemany(
            "INSERT OR IGNORE INTO finding_history(run_id, finding_id, status, finding) VALUES (?,?,?,?)",
            (
                (result.run_id, f.finding_id, f.evaluation_status, f.model_dump_json())
                for f in result.findings + result.provisional_history
            ),
        )

    def save(
        self,
        session: Session,
        *,
        kind: str,
        profile: str,
        input_hash: str | None = None,
        new_event_ids: tuple[str, ...] | None = None,
        removed_event_ids: tuple[str, ...] = (),
    ) -> AuditResult:
        result = session.result()
        with self.transaction() as db:
            if kind == "replay":
                # The process-local audit lock cannot serialize separate SQLite connections.
                db.execute("BEGIN IMMEDIATE")
                prior = db.execute(
                    "SELECT result,input_hash FROM audits WHERE run_id=?", (result.run_id,)
                ).fetchone()
                if prior is not None:
                    if prior["input_hash"] != input_hash:
                        raise Conflict("Call ID already has different input under this audit profile.")
                    return AuditResult.model_validate_json(prior["result"])
            self._write(db, result, kind, profile, input_hash)
            if removed_event_ids:
                db.executemany(
                    "DELETE FROM events WHERE run_id=? AND event_id=?",
                    ((session.run_id, event_id) for event_id in removed_event_ids),
                )
            ids = session.by_id if new_event_ids is None else new_event_ids
            db.executemany(
                "INSERT INTO events VALUES (?,?,?,?,?,?)",
                (self._event_record(session, event_id) for event_id in ids),
            )
        return result

    @staticmethod
    def _event_record(session: Session, event_id: str):
        key, pending = session.by_id[event_id]
        event = pending.event
        clean = event.model_copy(update={"text": redact(event.text)}) if event.text else event
        return (
            session.run_id,
            event_id,
            event.sequence_number,
            key,
            pending.ingested_at.isoformat(),
            clean.model_dump_json(exclude_none=True),
        )

    def error(self, channel: str, code: str) -> None:
        with self.transaction() as db:
            db.execute(
                "INSERT INTO processing_errors(occurred_at,channel,code) VALUES (?,?,?)",
                (now().isoformat(), channel, code),
            )

    def _amend(self, db, row, message: str, evidence=None, rejected: bool = False) -> AuditResult:
        result = AuditResult.model_validate_json(row["result"])
        event = None if evidence is None else CallEvent.model_validate_json(evidence["event"])
        event_ids = (event.event_id,) if event else ()
        finding = Finding(
            finding_id=integrity_id(result.run_id, result.integrity_policy_id, message, event_ids),
            call_id=result.call.call_id,
            policy_id=result.integrity_policy_id,
            policy_version=result.call.policy_version,
            severity=result.integrity_severity,
            evaluator_type=Evaluator.INTEGRITY,
            decision=Decision.REVIEW_REQUIRED,
            evidence_event_ids=event_ids,
            evidence_excerpt=(event.text[:280] if event.text else event.event_type.value) if event else "",
            explanation=message,
            sequence_number=event.sequence_number if event else None,
            source_timestamp=event.timestamp if event else None,
            ingested_at=evidence["ingested_at"] if evidence else None,
            detected_at=now(),
            detection_ms=None,
            evaluation_status="unresolved",
        )
        changes = {
            "findings": tuple({f.finding_id: f for f in (finding, *result.findings)}.values()),
            "finalized": True,
            "decision": Decision.VIOLATION
            if (
                result.decision == Decision.VIOLATION
                or any(f.decision == Decision.VIOLATION for f in result.findings)
            )
            else Decision.REVIEW_REQUIRED,
        }
        if rejected:
            changes.update(
                received_events=result.received_events + 1, rejected_events=result.rejected_events + 1
            )
        updated = result.model_copy(update=changes)
        self._write(db, updated, row["kind"], row["profile"], row["input_hash"])
        return updated

    def seal_interrupted(self) -> None:
        with self.transaction() as db:
            rows = db.execute(
                "SELECT * FROM audits WHERE kind='live' AND finalized=0",
            ).fetchall()
            for row in rows:
                self._amend(db, row, "Live audit interrupted before finalization.")

    def after_close(self, event: CallEvent) -> tuple[str, AuditResult]:
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM audits WHERE call_id=? AND kind='live' AND finalized=1",
                (event.call_id,),
            ).fetchone()
            if row is None:
                raise KeyError(event.call_id)
            result = AuditResult.model_validate_json(row["result"])
            prior = db.execute(
                "SELECT * FROM events WHERE run_id=? AND (event_id=? OR sequence_number=?) "
                "ORDER BY event_id=? DESC LIMIT 1",
                (row["run_id"], event.event_id, event.sequence_number, event.event_id),
            ).fetchone()
            legacy = result.evaluator_version.startswith("core-1/")
            if prior and prior["fingerprint"] == fingerprint(event, legacy=legacy):
                updated = result.model_copy(
                    update={
                        "received_events": result.received_events + 1,
                        "duplicate_events": result.duplicate_events + 1,
                    }
                )
                self._write(db, updated, row["kind"], row["profile"], row["input_hash"])
                return "duplicate", updated
            message = LATE_EVENT
            if prior:
                message = REUSED_ID if prior["event_id"] == event.event_id else REUSED_SEQUENCE
            if prior is None:
                prior = db.execute(
                    "SELECT * FROM events WHERE run_id=? AND sequence_number<=? "
                    "ORDER BY sequence_number DESC LIMIT 1",
                    (row["run_id"], result.processed_events),
                ).fetchone()
            return "rejected", self._amend(db, row, message, evidence=prior, rejected=True)

    def get(self, call_id: str, *, kind: str | None = None) -> AuditResult | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT result FROM audits WHERE call_id=? AND (? IS NULL OR kind=?) "
                "ORDER BY (COALESCE(input_hash='synthetic',0) OR profile LIKE '%:synthetic') DESC, "
                "updated_at DESC, run_id DESC LIMIT 1",
                (call_id, kind, kind),
            ).fetchone()
        return AuditResult.model_validate_json(row["result"]) if row else None

    def events(self, run_id: str) -> list[dict]:
        import json

        with self.lock:
            rows = self.connection.execute(
                "SELECT event, ingested_at FROM events WHERE run_id=? ORDER BY sequence_number", (run_id,)
            ).fetchall()
        return [json.loads(row["event"]) | {"ingested_at": row["ingested_at"]} for row in rows]

    def detail(self, call_id: str) -> tuple[AuditResult, list[dict]] | None:
        with self.lock:
            result = self.get(call_id)
            return (result, self.events(result.run_id)) if result else None

    def run_detail(self, run_id: str) -> tuple[AuditResult, list[dict]] | None:
        with self.lock:
            row = self.connection.execute("SELECT result FROM audits WHERE run_id=?", (run_id,)).fetchone()
            return (AuditResult.model_validate_json(row["result"]), self.events(run_id)) if row else None

    def recent(self, limit: int, *, decision: str | None = None):
        with self.lock:
            rows = self.connection.execute(
                "SELECT result FROM audits WHERE (? IS NULL OR decision=?) "
                "ORDER BY updated_at DESC, run_id DESC LIMIT ?",
                (decision, decision, limit),
            ).fetchall()
        return [AuditResult.model_validate_json(row["result"]) for row in rows]

    def alerts(self, after: int, limit: int) -> list[dict]:
        import json

        with self.lock:
            rows = self.connection.execute(
                "SELECT cursor,finding FROM finding_history WHERE cursor>? ORDER BY cursor LIMIT ?",
                (after, limit),
            ).fetchall()
        return [{"cursor": row["cursor"], "finding": json.loads(row["finding"])} for row in rows]

    def metrics(self) -> dict:
        with self.lock:
            rows = self.connection.execute(
                "SELECT decision,COUNT(*) AS n FROM audits GROUP BY decision"
            ).fetchall()
            errors = self.connection.execute("SELECT COUNT(*) FROM processing_errors").fetchone()[0]
            events = self.connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            critical = self.connection.execute(
                "SELECT COUNT(DISTINCT run_id || ':' || finding_id) FROM finding_history "
                "WHERE json_extract(finding, '$.severity')='critical' AND status!='resolved'"
            ).fetchone()[0]
        decisions = {row["decision"]: row["n"] for row in rows}
        finalized = sum(decisions.get(status, 0) for status in ("PASS", "VIOLATION", "REVIEW_REQUIRED"))
        return {
            "decisions": decisions,
            "audit_runs": sum(decisions.values()),
            "finalized": finalized,
            "active": sum(decisions.values()) - finalized,
            "accepted_events": events,
            "critical_findings": critical,
            "errors": errors,
            "journal_mode": self.journal_mode,
        }
