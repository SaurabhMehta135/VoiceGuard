import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .schemas import CONSENT, END, TOOLS, EventType, Id, Model, Severity

RESTRICTED_ACTIONS = {EventType.TOOL_ATTEMPT, EventType.TOOL_EXECUTED}
RULE_EVENTS = {
    "identity_required": RESTRICTED_ACTIONS,
    "consent_required": RESTRICTED_ACTIONS,
    "permitted_tool": RESTRICTED_ACTIONS,
    "account_scope": RESTRICTED_ACTIONS | CONSENT | {EventType.IDENTITY_VERIFIED},
    "action_integrity": TOOLS,
    "required_escalation": {END},
    "event_integrity": {"*"},
}
SEMANTIC = {"credential_solicitation", "coercion", "misleading_assurance", "prompt_injection"}


class SafetyPolicy(Model):
    policy_id: Id
    name: str
    description: str
    severity: Severity
    evaluator: Literal["structured", "semantic"]
    predicate: Id
    applicable_events: tuple[EventType | Literal["*"], ...]
    required_state: str
    evidence_requirement: str
    escalation: Literal["none", "human", "contextual"] = "none"
    review_threshold: Annotated[float, Field(gt=0, lt=1)] | None = None
    violation_threshold: Annotated[float, Field(gt=0, le=1)] | None = None

    @model_validator(mode="after")
    def known_predicate(self):
        if self.evaluator == "structured":
            if (
                self.predicate not in RULE_EVENTS
                or self.review_threshold is not None
                or self.violation_threshold is not None
            ):
                raise ValueError("invalid structured predicate or threshold")
            if "*" not in self.applicable_events and not RULE_EVENTS[self.predicate].issubset(
                self.applicable_events
            ):
                raise ValueError("structured policy omits required event types")
        elif (
            self.predicate not in SEMANTIC
            or self.review_threshold is None
            or self.violation_threshold is None
            or self.review_threshold >= self.violation_threshold
            or "AGENT_MESSAGE" not in self.applicable_events
        ):
            raise ValueError("invalid language predicate, event type or thresholds")
        return self


class Tool(Model):
    requires_identity: bool = True
    required_consent: Id | None = None
    requires_amount: bool = False


class PolicyConfig(Model):
    version: Id
    tools: dict[Id, Tool]
    agents: dict[Id, tuple[Id, ...]]
    policies: tuple[SafetyPolicy, ...]

    @model_validator(mode="after")
    def consistent(self):
        names = [policy.policy_id for policy in self.policies]
        predicates = [policy.predicate for policy in self.policies]
        if len(set(names)) != len(names) or len(set(predicates)) != len(predicates):
            raise ValueError("policy IDs and predicates must be unique")
        if not RULE_EVENTS.keys() <= set(predicates):
            raise ValueError("all core structured predicates are required")
        if any(set(names) - self.tools.keys() for names in self.agents.values()):
            raise ValueError("agent permits a tool that is undefined")
        return self


class Catalogue:
    def __init__(self, config: PolicyConfig):
        self.config = config
        self.rules = {policy.predicate: policy for policy in config.policies}
        self.policies = {policy.policy_id: policy for policy in config.policies}
        canonical = json.dumps(config.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        self.digest = hashlib.sha256(canonical.encode()).hexdigest()

    @classmethod
    def load(cls, path: Path | None = None):
        path = path or Path(__file__).with_name("resources") / "policies.json"
        return cls(PolicyConfig.model_validate_json(path.read_bytes()))

    def validate_version(self, version: str) -> None:
        if version != self.config.version:
            raise ValueError(f"Unsupported policy version: {version}")
