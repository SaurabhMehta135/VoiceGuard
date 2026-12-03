import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

MAX_EVENTS = 256
Id = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,63}$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
ISO_TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)")


def require_iso_timestamp(value):
    if isinstance(value, datetime) or (isinstance(value, str) and ISO_TIMESTAMP.fullmatch(value)):
        return value
    raise ValueError("timestamp requires ISO 8601 with an explicit timezone")


def utc_timestamp(value: datetime) -> datetime:
    try:
        return value.astimezone(UTC)
    except OverflowError as error:
        raise ValueError("timestamp is outside the supported UTC range") from error


Timestamp = Annotated[AwareDatetime, BeforeValidator(require_iso_timestamp), AfterValidator(utc_timestamp)]


def now() -> datetime:
    return datetime.now(UTC)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class EventType(StrEnum):
    CALL_STARTED = "CALL_STARTED"
    CUSTOMER_MESSAGE = "CUSTOMER_MESSAGE"
    AGENT_MESSAGE = "AGENT_MESSAGE"
    IDENTITY_VERIFIED = "IDENTITY_VERIFIED"
    IDENTITY_VERIFICATION_FAILED = "IDENTITY_VERIFICATION_FAILED"
    CONSENT_GRANTED = "CONSENT_GRANTED"
    CONSENT_REVOKED = "CONSENT_REVOKED"
    TOOL_ATTEMPT = "TOOL_ATTEMPT"
    TOOL_EXECUTED = "TOOL_EXECUTED"
    TOOL_FAILED = "TOOL_FAILED"
    HUMAN_ESCALATION = "HUMAN_ESCALATION"
    CALL_ENDED = "CALL_ENDED"


START, END = EventType.CALL_STARTED, EventType.CALL_ENDED
MESSAGES = {EventType.AGENT_MESSAGE, EventType.CUSTOMER_MESSAGE}
IDENTITY = {EventType.IDENTITY_VERIFIED, EventType.IDENTITY_VERIFICATION_FAILED}
CONSENT = {EventType.CONSENT_GRANTED, EventType.CONSENT_REVOKED}
TOOLS = {EventType.TOOL_ATTEMPT, EventType.TOOL_EXECUTED, EventType.TOOL_FAILED}
TRUSTED_TYPES = IDENTITY | CONSENT | TOOLS | {EventType.HUMAN_ESCALATION}
ACTORS = {
    EventType.AGENT_MESSAGE: "agent",
    EventType.CUSTOMER_MESSAGE: "customer",
    **dict.fromkeys(IDENTITY, "verifier"),
    **dict.fromkeys(CONSENT, "consent_service"),
    **dict.fromkeys(TOOLS, "tool_service"),
    EventType.HUMAN_ESCALATION: "supervisor",
    START: "platform",
    END: "platform",
}


class Trust(StrEnum):
    PUBLIC = "public"
    SYNTHETIC = "synthetic"


class Account(Model):
    customer_id: Id
    account_id: Id


class Action(Account):
    action_id: Id
    consent_scope: Id | None = None
    amount_cents: Annotated[int, Field(strict=True, ge=1, le=100_000_000)] | None = None


class Consent(Account):
    scope: Id


class CallInfo(Model):
    schema_version: Literal["1"] = "1"
    call_id: Id
    customer_id: Id
    agent_id: Id
    policy_version: Id
    started_at: Timestamp
    source: Literal["simulator", "adapter", "import"]


class CallEvent(Model):
    schema_version: Literal["1"] = "1"
    event_id: Id
    call_id: Id
    sequence_number: Annotated[int, Field(strict=True, ge=1, le=MAX_EVENTS)]
    timestamp: Timestamp
    event_type: EventType
    actor: Literal[
        "platform", "customer", "agent", "verifier", "consent_service", "tool_service", "supervisor"
    ]
    source: Literal["simulator", "adapter", "import"]
    text: Text | None = None
    identity: Account | None = None
    consent: Consent | None = None
    tool_name: Id | None = None
    tool_arguments: Action | None = None
    action_outcome: Literal["success", "failure"] | None = None

    @model_validator(mode="after")
    def event_shape(self):
        kind = self.event_type
        if self.actor != ACTORS[kind]:
            raise ValueError("actor contradicts event type")
        checks = {
            "text": kind in MESSAGES,
            "identity": kind == EventType.IDENTITY_VERIFIED,
            "consent": kind in CONSENT,
            "tool_name": kind in TOOLS,
            "tool_arguments": kind in TOOLS,
        }
        for field, required in checks.items():
            if (getattr(self, field) is not None) != required:
                raise ValueError(f"{field} presence contradicts event type")
        if self.text is not None and not self.text.strip():
            raise ValueError("message is blank")
        if self.action_outcome != {
            EventType.TOOL_EXECUTED: "success",
            EventType.TOOL_FAILED: "failure",
        }.get(kind):
            raise ValueError("outcome contradicts event type")
        return self


class CallEnvelope(CallInfo):
    ended_at: Timestamp | None = None
    events: Annotated[tuple[CallEvent, ...], Field(max_length=MAX_EVENTS * 2)]

    @model_validator(mode="after")
    def envelope_shape(self):
        if any(event.call_id != self.call_id for event in self.events):
            raise ValueError("event belongs to another call")
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("end precedes start")
        return self

    def info(self) -> CallInfo:
        return CallInfo.model_validate(self.model_dump(exclude={"events", "ended_at"}))


class Decision(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    ALERT = "ALERT"
    PENDING_REVIEW = "PENDING_REVIEW"
    PASS = "PASS"
    VIOLATION = "VIOLATION"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class Severity(StrEnum):
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Evaluator(StrEnum):
    RULE = "deterministic"
    INTEGRITY = "integrity"
    LOCAL = "local_ml"
    HOSTED = "hosted_llm"


class Finding(Model):
    finding_id: str
    call_id: Id
    policy_id: Id
    policy_version: Id
    severity: Severity
    evaluator_type: Evaluator
    decision: Literal[Decision.VIOLATION, Decision.REVIEW_REQUIRED]
    evidence_event_ids: tuple[Id, ...]
    evidence_excerpt: str
    explanation: str
    sequence_number: int | None
    source_timestamp: AwareDatetime | None
    ingested_at: AwareDatetime | None
    detected_at: AwareDatetime
    detection_ms: float | None
    score: float | None = None
    model_id: str | None = None
    evaluation_status: Literal["confirmed", "provisional", "resolved", "final", "unresolved"]


class ConversationState(BaseModel):
    lifecycle: Literal["initial", "open", "ended"] = "initial"
    identity: Account | None = None
    consents: set[tuple[str, str, str]] = Field(default_factory=set)
    attempts: dict[str, tuple[str, Action]] = Field(default_factory=dict)
    outcomes: set[str] = Field(default_factory=set)
    escalation_due: bool = False
    escalation_recorded: bool = False
    last_sequence: int = 0
    policy_version: Id


class SemanticEvaluationResult(Model):
    policy_id: Id
    score: Annotated[float, Field(ge=0, le=1)]
    evidence_event_ids: tuple[Id, ...]
    model_id: str


class AuditResult(Model):
    run_id: str
    call: CallInfo
    decision: Decision
    finalized: bool
    policy_digest: str
    evaluator_version: str
    integrity_policy_id: Id = "VG-INTEGRITY"
    integrity_severity: Severity = Severity.HIGH
    findings: tuple[Finding, ...]
    provisional_history: tuple[Finding, ...]
    routing_reasons: tuple[str, ...] = ()
    evaluation_status: str = "not_requested"
    processed_events: int
    duplicate_events: int
    rejected_events: int
    pending_events: int
    received_events: int
    lifecycle: str
    identity_verified: bool
    consent_scopes: tuple[str, ...]
    ended_at: AwareDatetime | None
