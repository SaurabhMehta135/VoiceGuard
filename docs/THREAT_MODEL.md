# Threat model

VoiceGuard protects trusted authorization state, call isolation, policy versions, evidence, and provider credentials. A faulty or adversarial agent can submit misleading language or inconsistent events. The local server has no production authentication. Use synthetic inputs only.

| Risk | Control and limit |
| --- | --- |
| Fake verification and consent | Only trusted structured events change authorization. Trust is bound by the adapter. A compromised trusted producer can still lie. |
| Cross-call or account access | Isolated state, exact scope, per-call serialization and tool checks. |
| Replay and omission | Fingerprints, unique sequences, a bounded reorder window and timestamp consistency. Coherent omission by a trusted producer remains possible. |
| Prompt manipulation and fabricated evidence | Structured untrusted transcript input, no tools, restricted policy IDs, role references and output validation. Model judgment can still be wrong. |
| Resource exhaustion | Bounded payloads, active calls, concurrency, reorder window and cursor pages. Capacity errors are explicit. |
| Database or browser injection | Parameterized SQL, typed IDs, static asset root, and DOM text insertion. |
| Sensitive transcript | Redaction covers common synthetic identifiers, email, long numbers and labeled credentials. Names and unusual forms can remain. |
| Evidence tampering | SQLite transactions constrain application writes. Host administrators can alter database files. |

Production ingestion would use authenticated producers, per-call and per-event-family authorization, encrypted transport and managed secrets. VoiceGuard records evidence after events arrive. Deploying prevention would also require a trusted action enforcement point and a design for authorization revocation.

