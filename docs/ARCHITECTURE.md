# Architecture

`schemas.py` validates typed events and envelopes. `policy.Catalogue` validates and hashes the loaded configuration. `engine.Session` processes one call. `service.Auditor` binds trust, serializes live state, and uses the same session for live events and historical envelopes. The catalogue, model, router and trust identify historical execution profiles.

## Ordering and state

The session indexes events by ID and sequence. Identical fingerprints are idempotent. An event with a future sequence waits in a bounded reorder window. Delivery drains the contiguous prefix and verifies timestamps against an independent high-water mark. Conflicts and exceeded windows create integrity evidence. The core freezes incomplete evidence at finalization and never infers permissions from prose.

| Transition | Requirement and effect |
| --- | --- |
| Start | Sequence one, timestamp equal to metadata, initial → open. |
| Verify | Trusted current event for the call customer. Replaces authorized account and clears prior consent. |
| Failed verification | Trusted evidence clears identity and all consents. |
| Grant or revoke | Trusted grant adds an exact customer/account/scope tuple within verified scope. Revocation removes that exact tuple. |
| Tool event | Trusted event is checked against the configured tool, agent, state, and unique attempt/outcome pairing. |
| Escalation | Trusted, current supervisor record clears outstanding escalation. A later violation can require a fresh record. |
| End | Marks the call ended and checks for required escalation and unresolved attempts. |
| Finalize | Checks completeness, evaluates full language context and issues the verdict. |

An unauthorized attempt yields a concern. A trusted executed action against an exact policy creates a confirmed violation once the relevant ordered prefix is available. A later authorization event cannot retroactively authorize an earlier action. An outcome within an unresolved gap remains buffered and reviewable. Missing pairing evidence also remains reviewable unless another rule confirms a violation. A regressing grant cannot restore a revoked scope. Catalogue validation rejects configurations that omit required event applicability.

## Language and decisions

The experimental hosted-primary profile requires a validated Groq assessment at finalization for trusted synthetic calls with complete evidence. Local language detections persist as provisional alerts. The finalization hook reconciles concerns by semantic policy and exact agent turn. An unmatched concern goes to review unless the hosted response supplies affirmative evidence for that anchor. The result records failure or completion and retains both original and resolution history. Public adapters retain their local context and cannot start hosted inference using transcript text. [Hosted-primary protocol](HOSTED_PRIMARY_EVALUATION.md)

The Phase 5 research runner uses the same deterministic replay and reads only normalized, redacted message windows. Its NLI hypotheses cannot supply structured authority or change a production verdict. The SQLite benchmark attaches inference only at the existing finalization hook and persists its evaluation status. The inference slot is bounded and the probe runs outside the registry and write transaction. [Phase 5 design and results](ADVANCED_SEMANTIC.md)

`LocalModel` scores each agent turn with separate features for adjacent customer turns. Post-call scoring may see a following customer turn. The optional contextual profile adds a bounded second-turn lookback, labeled contrasts and role-marked concept features. The selected model ID and policy digest identify the profile for replay. Full replay runs both scoring passes for the same routing evidence. [Profile evaluation](SEMANTIC_OPTIMIZATION.md)

On eligible synthetic calls the hosted `Router` handles local uncertainty, context changes and a seeded sample of locally clear calls. It skips calls that already have an automatic local semantic violation. Provider evidence must name actual agent turns and known semantic policies. For indirect credential claims, the adapter checks nearby customer references when the agent relies on a recognizable antecedent. The hosted response adds evidence only. Confirmed deterministic and semantic violations remain in the decision, and uncertain hosted claims can contribute to review. Public input alone cannot establish complete structured evidence, and a hybrid run without agent messages requires review. Live provisional findings remain in the history, including later resolution records.

## Concurrency and persistence

Live calls have a bounded registry and a lock per call. Updating a bounded candidate session and committing it before replacing the current session keeps memory and SQLite consistent on a failed write. An adjacent database lock file grants live ownership to one process. Idle live calls are sealed after the configured timeout. A restart that takes ownership seals interrupted calls for review and preserves confirmed violations. Historical replay can coexist with the live writer and creates its own versioned run.

Historical paths process independent calls with striped locks and a bounded worker submission window. The final replay write checks the immutable input hash and commits under one SQLite write transaction, including when concurrent processes both miss the initial result lookup. Input backpressure pauses the producer at capacity. Hosted inference uses a separate fail-fast semaphore and request budgets. The real-time ingest path never waits for a network inference. A hosted finalization can wait for that specific call's verdict.

SQLite WAL stores redacted events, run snapshots, finding history and processing error codes in transactions. The process uses one serialized connection. Accepted records buffered beyond a later-established end are rejected and removed from the accepted event table atomically. A late delivery after finalization updates the duplicate counter or adds an integrity amendment. Cursor polling bounds each page and preserves committed history for reconnecting clients. Call-ID detail prefers trusted runs. The dashboard opens the exact selected list row through `GET /v1/runs/{run_id}`. Per-run counts reconcile received with processed, duplicate, rejected and pending records. Malformed input before model validation is counted by the adapter.

