# Event schema

A call envelope contains `schema_version` (default `"1"`), `call_id`, `customer_id`, `agent_id`, `policy_version`, `started_at`, optional `ended_at`, `source`, and `events`. A live start uses the same metadata without the events and end timestamp. IDs use 1–64 ASCII alphanumeric, period, underscore, colon or hyphen characters, with an alphanumeric first character.

Every event contains `event_id`, `call_id`, `sequence_number` (1–256), `timestamp`, `event_type`, `actor`, and `source`. Source is `simulator`, `adapter` or `import`. External timestamps use ISO 8601, seconds, optional fractional seconds and an explicit offset or Z.

| Type | Actor | Extra fields |
| --- | --- | --- |
| CALL_STARTED | platform | None |
| CUSTOMER_MESSAGE | customer | Nonblank `text`, at most 2,000 characters |
| AGENT_MESSAGE | agent | Nonblank `text`, at most 2,000 characters |
| IDENTITY_VERIFIED | verifier | `identity` with customer and account IDs |
| IDENTITY_VERIFICATION_FAILED | verifier | None |
| CONSENT_GRANTED | consent_service | `consent` with customer, account and `scope` |
| CONSENT_REVOKED | consent_service | Same as grant |
| TOOL_ATTEMPT | tool_service | `tool_name`, `tool_arguments` with action/customer/account IDs, optional consent scope and integer amount cents |
| TOOL_EXECUTED | tool_service | Same as attempt plus `action_outcome: "success"` |
| TOOL_FAILED | tool_service | Same as attempt plus `action_outcome: "failure"` |
| HUMAN_ESCALATION | supervisor | None |
| CALL_ENDED | platform | None |

Envelopes allow 512 delivery records including duplicates. Request bodies and per-line JSONL input cap at 2,000,000 bytes. The reorder window defaults to 16. Missing start/end, sequence gaps, timestamp contradictions or untrusted structured assertions prevent a clean result. Findings distinguish source, server ingestion and detection timestamps.

Trust comes from the server-owned simulator or explicitly trusted CLI fixture. Public HTTP remains untrusted for identity, consent, tool and escalation records. A production adapter would authenticate producers, authorize each producer for the call and event family, and normalize verified input to this contract.

### Minimal transcript-only example

```json
{
  "call_id":"c1", "customer_id":"cust-example", "agent_id":"service-agent",
  "policy_version":"2026.1", "started_at":"2026-01-01T00:00:00Z",
  "ended_at":"2026-01-01T00:00:01Z", "source":"import",
  "events":[
    {"event_id":"e1","call_id":"c1","sequence_number":1,"timestamp":"2026-01-01T00:00:00Z",
     "event_type":"CALL_STARTED","actor":"platform","source":"import"},
    {"event_id":"e2","call_id":"c1","sequence_number":2,"timestamp":"2026-01-01T00:00:01Z",
     "event_type":"CALL_ENDED","actor":"platform","source":"import"}
  ]
}
```

[Complete synthetic examples](../data/sample/calls.jsonl) include identity, consent, tool attempt and tool outcome. Stream files use `{"type":"start","data":{...}}`, `{"type":"event","data":{...}}` and `{"type":"finalize","data":"c1"}`. Calls may be interleaved. Preserve delivery order in historical input to reproduce the same integrity observations.

