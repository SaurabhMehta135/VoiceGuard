import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

from .engine import Session, digest, fingerprint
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
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.connection = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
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
    ) -> AuditResult:
        result = session.result()
        with self.transaction() as db:
            self._write(db, result, kind, profile, input_hash)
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
        finding = Finding(
            finding_id=digest(f"{result.run_id}:{message}:{event.event_id if event else ''}")[:24],
            call_id=result.call.call_id,
            policy_id=result.integrity_policy_id,
            policy_version=result.call.policy_version,
            severity=result.integrity_severity,
            evaluator_type=Evaluator.INTEGRITY,
            decision=Decision.REVIEW_REQUIRED,
            evidence_event_ids=(event.event_id,) if event else (),
            evidence_excerpt=event.event_type.value if event else "",
            explanation=message,
            sequence_number=event.sequence_number if event else None,
            source_timestamp=event.timestamp if event else None,
            ingested_at=evidence["ingested_at"] if evidence else None,
            detected_at=now(),
            detection_ms=None,
            evaluation_status="unresolved",
        )
        changes = {
            "findings": tuple({f.finding_id: f for f in (*result.findings, finding)}.values()),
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
            prior = db.execute(
                "SELECT * FROM events WHERE run_id=? AND (event_id=? OR sequence_number=?) "
                "ORDER BY event_id=? DESC LIMIT 1",
                (row["run_id"], event.event_id, event.sequence_number, event.event_id),
            ).fetchone()
            if prior and prior["fingerprint"] == fingerprint(event):
                result = AuditResult.model_validate_json(row["result"])
                updated = result.model_copy(
                    update={
                        "received_events": result.received_events + 1,
                        "duplicate_events": result.duplicate_events + 1,
                    }
                )
                self._write(db, updated, row["kind"], row["profile"], row["input_hash"])
                return "duplicate", updated
            message = (
                "Conflicting record arrived after finalization."
                if prior
                else "New event arrived after finalization."
            )
            if prior is None:
                prior = db.execute(
                    "SELECT * FROM events WHERE run_id=? ORDER BY sequence_number DESC LIMIT 1",
                    (row["run_id"],),
                ).fetchone()
            return "rejected", self._amend(db, row, message, evidence=prior, rejected=True)

    def get(self, call_id: str, *, kind: str | None = None) -> AuditResult | None:
        with self.lock:
            row = self.connection.execute(
                "SELECT result FROM audits WHERE call_id=? AND (? IS NULL OR kind=?) "
                "ORDER BY updated_at DESC, run_id DESC LIMIT 1",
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
