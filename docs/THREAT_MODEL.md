# Threat model

VoiceGuard protects trusted authorization state, call isolation, policy versions, evidence, and provider credentials. A faulty or adversarial agent can submit misleading language or inconsistent events. The local server has no production authentication. Use synthetic inputs only.

| Risk | Control and limit |
| --- | --- |
| Fake verification and consent | Only trusted structured events change authorization. Trust is bound by the adapter. A compromised trusted producer can still lie. |
| Cross-call or account access | Isolated state, exact scope, per-call serialization, tool checks and trusted call-detail priority. Local API users can read the shared synthetic audit history. |
| Replay and omission | Exact fingerprints, unique sequences, a bounded reorder window and timestamp consistency. Public evidence cannot attest completeness. Coherent omission by a trusted producer remains possible. |
| Prompt manipulation and fabricated evidence | Structured untrusted transcript input, no tools, restricted policy IDs, role references and output validation. Model judgment can still be wrong. |
| Resource exhaustion | Bounded payloads, active calls, concurrency, reorder window and cursor pages. Capacity errors are explicit. Storage and alert history grow across calls. |
| Database or browser injection | Parameterized SQL, typed IDs, static asset root, and DOM text insertion. |
| Sensitive transcript | Redaction covers common synthetic identifiers, email, long numbers and labeled credentials. Names and unusual forms can remain. |
| Evidence tampering | SQLite transactions constrain application writes and a local advisory lock protects live recovery. Local processes with file permissions can alter records or ignore the advisory lock. |

The server binds to loopback. Host and browser Origin checks limit browser interaction. They grant no tenant authorization. Policy configuration is validated JSON, SQL parameters are bound and static assets come from a fixed directory. Operator paths and file permissions are part of the trusted environment. Production ingestion requires authenticated producers, per-call and per-event-family authorization, encrypted transport and managed secrets. Prevention requires a trusted action enforcement point and revocation semantics.

