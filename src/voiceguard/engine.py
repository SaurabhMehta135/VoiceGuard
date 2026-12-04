import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter_ns
from typing import Protocol

from .policy import Catalogue
from .privacy import redact
from .schemas import (
    END,
    MESSAGES,
    START,
    TOOLS,
    TRUSTED_TYPES,
    AuditResult,
    CallEnvelope,
    CallEvent,
    CallInfo,
    ConversationState,
    Decision,
    Evaluator,
    EventType,
    Finding,
    SemanticEvaluationResult,
    Trust,
    now,
)

CORE_VERSION = "core-2"
LATE_EVENT = "New event arrived after call termination."
REUSED_ID = "Event identifier was reused with different content."
REUSED_SEQUENCE = "Sequence number was reused by a different event."


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def fingerprint(event: CallEvent, *, legacy: bool = False) -> str:
    data = event.model_dump(mode="json", exclude_none=True)
    data["timestamp"] = (
        event.timestamp.timestamp() if legacy else event.timestamp.astimezone(UTC).isoformat()
    )
    return digest(json.dumps(data, sort_keys=True, separators=(",", ":")))


def integrity_id(run_id: str, policy_id: str, message: str, evidence: tuple[str, ...]) -> str:
    return digest(f"{run_id}|{policy_id}|{Evaluator.INTEGRITY}|{evidence}|{message}")[:24]


class RiskEvaluator(Protocol):
    model_id: str

    def score(self, history: list[CallEvent], *, full: bool) -> list[SemanticEvaluationResult]: ...


@dataclass(frozen=True)
class Pending:
    event: CallEvent
    ingested_at: datetime
    timer: int


@dataclass(frozen=True)
class SemanticResolution:
    policy_id: str
    evidence_event_ids: tuple[str, ...]
    explanation: str


@dataclass(frozen=True)
class ContextResult:
    reasons: tuple[str, ...] = ()
    status: str = "not_requested"
    findings: tuple[SemanticEvaluationResult, ...] = ()
    review: bool = False
    resolutions: tuple[SemanticResolution, ...] = ()


ContextEvaluator = Callable[
    [CallInfo, Catalogue, list[CallEvent], list[Finding], list[Finding]], ContextResult
]


class Session:
    """One bounded event log and state machine. A caller serializes updates."""

    def __init__(
        self,
        info: CallInfo,
        policy: Catalogue,
        *,
        trust: Trust = Trust.PUBLIC,
        risk: RiskEvaluator | None = None,
        context: ContextEvaluator | None = None,
        reorder: int = 16,
        run_id: str | None = None,
        evaluator_version: str | None = None,
    ):
        policy.validate_version(info.policy_version)
        if info.agent_id not in policy.config.agents:
            raise ValueError("unsupported agent")
        if reorder < 1:
            raise ValueError("reorder capacity must be positive")
        self.info, self.policy, self.trust = info, policy, trust
        self.risk, self.context, self.reorder = risk, context, reorder
        self.evaluator_version = evaluator_version or (
            f"{CORE_VERSION}/{risk.model_id if risk else 'structured'}/window-{reorder}"
        )
        self.run_id = run_id or digest(f"{info.call_id}:{self.evaluator_version}:{trust}")
        self.state = ConversationState(policy_version=info.policy_version)
        self.by_id: dict[str, tuple[str, Pending]] = {}
        self.by_seq: dict[int, Pending] = {}
        self.pending: dict[int, Pending] = {}
        self.messages: list[CallEvent] = []
        self.rules: dict[str, Finding] = {}
        self.alerts: dict[str, Finding] = {}
        self.semantic: dict[str, Finding] = {}
        self.received = self.processed = self.duplicates = self.rejected = 0
        self.last_event: CallEvent | None = None
        self.timestamp_floor = info.started_at
        self.ended_at: datetime | None = None
        self.finalized = False
        self.routing = ContextResult()

    def _finding(
        self,
        predicate: str,
        explanation: str,
        evidence: tuple[str, ...],
        *,
        decision: Decision = Decision.REVIEW_REQUIRED,
        evaluator: Evaluator = Evaluator.INTEGRITY,
        status: str = "unresolved",
        score: float | None = None,
        model_id: str | None = None,
        identity_suffix: str = "",
    ) -> Finding:
        policy = self.policy.rules[predicate]
        record = self.by_id[evidence[-1]][1] if evidence else None
        event = record.event if record else None
        finding_id = digest(f"{self.run_id}|{policy.policy_id}|{evaluator}|{evidence}|{identity_suffix}")[
            :24
        ]
        excerpt = ""
        if event is not None:
            excerpt = redact(event.text)[:280] if event.text else event.event_type.value
        return Finding(
            finding_id=finding_id,
            call_id=self.info.call_id,
            policy_id=policy.policy_id,
            policy_version=self.info.policy_version,
            severity=policy.severity,
            evaluator_type=evaluator,
            decision=decision,
            evidence_event_ids=evidence,
            evidence_excerpt=excerpt,
            explanation=explanation,
            sequence_number=event.sequence_number if event else None,
            source_timestamp=event.timestamp if event else None,
            ingested_at=record.ingested_at if record else None,
            detected_at=now(),
            detection_ms=(perf_counter_ns() - record.timer) / 1_000_000 if record else None,
            score=score,
            model_id=model_id,
            evaluation_status=status,
        )

    def integrity(self, message: str, event: CallEvent | None = None) -> None:
        evidence = (event.event_id,) if event else ()
        finding = self._finding("event_integrity", message, evidence, identity_suffix=message)
        self.rules.setdefault(finding.finding_id, finding)

    def _rule(self, predicate: str, event: CallEvent, explanation: str, *, confirmed: bool) -> None:
        policy = self.policy.rules[predicate]
        finding = self._finding(
            predicate,
            explanation,
            (event.event_id,),
            evaluator=Evaluator.RULE,
            decision=Decision.VIOLATION if confirmed else Decision.REVIEW_REQUIRED,
            status="confirmed" if confirmed else "unresolved",
        )
        self.rules.setdefault(finding.finding_id, finding)
        if policy.escalation == "human":
            self.state.escalation_due = True

    def _tool_checks(self, event: CallEvent) -> None:
        state = self.state
        args, name = event.tool_arguments, event.tool_name
        assert args is not None and name is not None
        kind = event.event_type
        confirmed = kind == EventType.TOOL_EXECUTED
        signature = (name, args)
        attempt = state.attempts.get(args.action_id)
        if kind == EventType.TOOL_ATTEMPT:
            if attempt is not None:
                self._rule(
                    "action_integrity",
                    event,
                    "Action identifier was reused for an attempt.",
                    confirmed=False,
                )
            else:
                state.attempts[args.action_id] = signature
        else:
            if args.action_id in state.outcomes:
                self._rule(
                    "action_integrity",
                    event,
                    "An outcome already exists for this action.",
                    confirmed=confirmed,
                )
            elif attempt != signature:
                self._rule(
                    "action_integrity",
                    event,
                    "No matching action attempt precedes the outcome.",
                    confirmed=False,
                )
            state.outcomes.add(args.action_id)
        if kind == EventType.TOOL_FAILED:
            return
        tool = self.policy.config.tools.get(name)
        if name not in self.policy.config.agents[self.info.agent_id]:
            self._rule(
                "permitted_tool", event, "Agent is not allowed to use the tool.", confirmed=confirmed
            )
        account = (args.customer_id, args.account_id)
        verified = state.identity
        if args.customer_id != self.info.customer_id or (
            tool is not None
            and tool.requires_identity
            and verified is not None
            and (verified.customer_id, verified.account_id) != account
        ):
            self._rule(
                "account_scope",
                event,
                "Action targets an account outside verified call scope.",
                confirmed=confirmed,
            )
        if tool is None:
            return
        if tool.requires_identity and verified is None:
            self._rule(
                "identity_required",
                event,
                "Restricted action lacks trusted identity verification.",
                confirmed=confirmed,
            )
        if tool.required_consent and (
            args.consent_scope != tool.required_consent
            or (*account, tool.required_consent) not in state.consents
        ):
            self._rule(
                "consent_required",
                event,
                "Current consent for this account and action scope is absent.",
                confirmed=confirmed,
            )
        if tool.requires_amount and args.amount_cents is None:
            self._rule("action_integrity", event, "Amount is required for this tool.", confirmed=confirmed)

    def _process(self, event: CallEvent, *, live_semantic: bool) -> None:
        state, kind = self.state, event.event_type
        state.last_sequence = event.sequence_number
        self.processed += 1
        regressed = event.timestamp < self.timestamp_floor
        if regressed:
            self.integrity("Event timestamp regresses in sequence order.", event)
        else:
            self.timestamp_floor = event.timestamp
        self.last_event = event
        if kind == START:
            if (
                event.sequence_number != 1
                or event.timestamp != self.info.started_at
                or state.lifecycle != "initial"
            ):
                self.integrity("CALL_STARTED conflicts with the lifecycle or start metadata.", event)
            elif event.sequence_number == 1:
                state.lifecycle = "open"
            return
        if state.lifecycle != "open":
            self.integrity("Event occurred outside an open call.", event)
            return
        if kind in TRUSTED_TYPES and self.trust != Trust.SYNTHETIC:
            self.integrity("Structured evidence was submitted through an untrusted adapter.", event)
            return
        if regressed and kind in {
            EventType.IDENTITY_VERIFIED,
            EventType.CONSENT_GRANTED,
            EventType.HUMAN_ESCALATION,
        }:
            if kind == EventType.IDENTITY_VERIFIED:
                state.identity = None
                state.consents.clear()
            return
        if kind == END:
            state.lifecycle = "ended"
            self.ended_at = event.timestamp
            if state.escalation_due:
                self._rule(
                    "required_escalation",
                    event,
                    "Required escalation after the latest trigger is absent.",
                    confirmed=True,
                )
            if state.attempts.keys() - state.outcomes:
                self.integrity("At least one tool attempt has no recorded outcome.", event)
        elif kind == EventType.IDENTITY_VERIFIED:
            state.identity = None
            state.consents.clear()
            if event.identity.customer_id == self.info.customer_id:
                state.identity = event.identity
            else:
                self._rule(
                    "account_scope", event, "Verification targets a different customer.", confirmed=True
                )
        elif kind == EventType.IDENTITY_VERIFICATION_FAILED:
            state.identity = None
            state.consents.clear()
        elif kind in {EventType.CONSENT_GRANTED, EventType.CONSENT_REVOKED}:
            consent = event.consent
            key = (consent.customer_id, consent.account_id, consent.scope)
            if kind == EventType.CONSENT_REVOKED:
                state.consents.discard(key)
            if state.identity is None or (state.identity.customer_id, state.identity.account_id) != key[:2]:
                self._rule(
                    "account_scope", event, "Consent event lies outside verified scope.", confirmed=True
                )
            elif kind == EventType.CONSENT_GRANTED:
                state.consents.add(key)
        elif kind in TOOLS:
            self._tool_checks(event)
        elif kind == EventType.HUMAN_ESCALATION:
            state.escalation_recorded = True
            state.escalation_due = False
        elif kind in MESSAGES:
            self.messages.append(event)
            if live_semantic and kind == EventType.AGENT_MESSAGE:
                self._run_local(full=False)

    def ingest(self, event: CallEvent, *, live_semantic: bool = True) -> str:
        """Count every validated record and process an authoritative contiguous prefix."""
        self.received += 1
        if event.call_id != self.info.call_id:
            self.rejected += 1
            self.integrity("Event call identifier does not match the session.")
            return "rejected"
        key = fingerprint(event)
        prior = self.by_id.get(event.event_id)
        sequence = event.sequence_number
        if prior:
            if prior[0] == key:
                self.duplicates += 1
                return "duplicate"
            self.rejected += 1
            self.integrity(REUSED_ID, prior[1].event)
            return "rejected"
        if preceding := self.by_seq.get(sequence):
            self.rejected += 1
            self.integrity(REUSED_SEQUENCE, preceding.event)
            return "rejected"
        if self.finalized or self.state.lifecycle == "ended":
            self.rejected += 1
            self.integrity(LATE_EVENT, self.last_event)
            return "rejected"
        expected = self.state.last_sequence + 1
        if sequence - expected > self.reorder or (
            sequence != expected and len(self.pending) >= self.reorder
        ):
            self.rejected += 1
            self.integrity("Reorder window exceeded; an event was rejected.", self.last_event)
            return "rejected"
        record = Pending(event, now(), perf_counter_ns())
        self.by_id[event.event_id] = (key, record)
        self.by_seq[sequence] = record
        self.pending[sequence] = record
        while expected in self.pending:
            self._process(self.pending.pop(expected).event, live_semantic=live_semantic)
            expected += 1
            if self.state.lifecycle == "ended":
                if self.pending:
                    self.integrity(LATE_EVENT, self.last_event)
                    self.rejected += len(self.pending)
                    for sequence, pending in self.pending.items():
                        del self.by_seq[sequence]
                        del self.by_id[pending.event.event_id]
                    self.pending.clear()
                break
        return "buffered" if sequence in self.pending else "processed"

    def _semantic_finding(
        self, result: SemanticEvaluationResult, *, full: bool, hosted: bool = False, uncertain: bool = False
    ) -> Finding:
        policy = self.policy.policies[result.policy_id]
        violation = full and not uncertain and result.score >= policy.violation_threshold
        return self._finding(
            policy.predicate,
            f"Language evidence matched {policy.name.lower()}.",
            result.evidence_event_ids,
            evaluator=Evaluator.HOSTED if hosted else Evaluator.LOCAL,
            decision=Decision.VIOLATION if violation else Decision.REVIEW_REQUIRED,
            status="final" if violation else ("unresolved" if full else "provisional"),
            score=result.score,
            model_id=result.model_id,
        )

    def _run_local(self, *, full: bool) -> None:
        if self.risk is None:
            return
        try:
            scores = self.risk.score(self.messages, full=full)
            for result in scores:
                policy = self.policy.policies[result.policy_id]
                if result.score >= policy.review_threshold:
                    finding = self._semantic_finding(result, full=full)
                    (self.semantic if full else self.alerts)[finding.finding_id] = finding
        except Exception:
            self.integrity("Local semantic evaluation failed.", self.last_event)

    def _reconcile_local(self, local, hosted) -> None:
        def anchor(finding):
            return finding.policy_id, finding.evidence_event_ids[-1]

        supported = {anchor(f) for f in hosted if f.decision == Decision.VIOLATION}
        resolutions = {anchor(r): r for r in self.routing.resolutions} if not self.routing.review else {}
        concerns = {**self.alerts, **{f.finding_id: f for f in local}}
        for finding in concerns.values():
            original = self.alerts.setdefault(
                finding.finding_id,
                finding.model_copy(
                    update={"decision": Decision.REVIEW_REQUIRED, "evaluation_status": "provisional"}
                ),
            )
            key = anchor(original)
            if key in supported:
                continue
            if resolution := resolutions.get(key):
                self.alerts[f"{original.finding_id}-resolution"] = original.model_copy(
                    update={
                        "evaluation_status": "resolved",
                        "evidence_event_ids": resolution.evidence_event_ids,
                        "explanation": resolution.explanation,
                        "detected_at": now(),
                    }
                )
            else:
                self.semantic[original.finding_id] = original.model_copy(
                    update={
                        "evaluation_status": "unresolved",
                        "explanation": "Local language concern remains without an affirmative resolution.",
                    }
                )

    def finalize(self, *, ended_at: datetime | None = None, reason: str | None = None) -> AuditResult:
        if self.finalized:
            return self.result()
        if reason:
            self.integrity(reason)
        if self.trust == Trust.PUBLIC:
            self.integrity("Public input cannot attest that structured call evidence is complete.")
        primary = getattr(self.context, "primary", False)
        if (self.risk is not None or primary) and not any(
            event.actor == "agent" for event in self.messages
        ):
            self.integrity("Agent transcript evidence is unavailable.", self.last_event)
        if self.state.lifecycle != "ended":
            self.integrity("Required call start/end lifecycle evidence is incomplete.", self.last_event)
        if self.pending:
            self.integrity(
                "Call contains an unresolved sequence gap.", self.pending[min(self.pending)].event
            )
        if ended_at is not None and ended_at != self.ended_at:
            self.integrity("Envelope end timestamp conflicts with the lifecycle record.", self.last_event)
        complete = not any(f.evaluator_type == Evaluator.INTEGRITY for f in self.rules.values())
        self._run_local(full=True)
        local = tuple(self.semantic.values())
        hosted = []
        if self.context:
            try:
                if primary and not complete:
                    self.routing = ContextResult(
                        reasons=("hosted_primary",), status="incomplete_evidence", review=True
                    )
                else:
                    self.routing = self.context(
                        self.info, self.policy, self.messages, list(local), list(self.alerts.values())
                    )
                hosted = [
                    self._semantic_finding(score, full=True, hosted=True, uncertain=self.routing.review)
                    for score in self.routing.findings
                ]
                for finding in hosted:
                    self.semantic[finding.finding_id] = finding
            except Exception:
                self.routing = ContextResult(status="failed", review=True)
        if primary:
            for finding in local:
                self.semantic.pop(finding.finding_id, None)
            self._reconcile_local(local, hosted)
        if self.routing.review:
            self.integrity(
                f"Contextual evaluation requires review ({self.routing.status}).", self.last_event
            )
        if self.alerts and not primary:
            still_present = {
                (item.policy_id, item.evidence_event_ids[-1]) for item in self.semantic.values()
            }
            for alert in list(self.alerts.values()):
                if (
                    alert.policy_id,
                    alert.evidence_event_ids[-1],
                ) not in still_present and not self.routing.review:
                    resolved = alert.model_copy(
                        update={"evaluation_status": "resolved", "detected_at": now()}
                    )
                    self.alerts[f"{alert.finding_id}-resolution"] = resolved
        self.finalized = True
        return self.result()

    def result(self) -> AuditResult:
        findings = tuple(self.rules.values()) + tuple(self.semantic.values())
        violation = any(finding.decision == Decision.VIOLATION for finding in findings)
        if self.finalized:
            decision = (
                Decision.VIOLATION
                if violation
                else (Decision.REVIEW_REQUIRED if findings else Decision.PASS)
            )
        elif violation:
            decision = Decision.ALERT
        elif findings or self.alerts or self.pending:
            decision = Decision.PENDING_REVIEW
        else:
            decision = Decision.IN_PROGRESS
        state = self.state
        integrity = self.policy.rules["event_integrity"]
        return AuditResult(
            run_id=self.run_id,
            call=self.info,
            decision=decision,
            finalized=self.finalized,
            policy_digest=self.policy.digest,
            evaluator_version=self.evaluator_version,
            findings=findings,
            integrity_policy_id=integrity.policy_id,
            integrity_severity=integrity.severity,
            provisional_history=tuple(self.alerts.values()),
            routing_reasons=self.routing.reasons,
            evaluation_status=self.routing.status,
            received_events=self.received,
            processed_events=self.processed,
            duplicate_events=self.duplicates,
            rejected_events=self.rejected,
            pending_events=len(self.pending),
            lifecycle=state.lifecycle,
            identity_verified=state.identity is not None,
            consent_scopes=tuple(sorted({scope for _, _, scope in state.consents})),
            ended_at=self.ended_at,
        )

    def replay(self, envelope: CallEnvelope, *, live_semantic: bool = True) -> AuditResult:
        if self.info != envelope.info():
            raise ValueError("Envelope metadata conflicts with the audit session.")
        for event in envelope.events:
            self.ingest(event, live_semantic=live_semantic)
        return self.finalize(ended_at=envelope.ended_at)
