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

An unauthorized attempt yields a concern. A trusted executed action against an exact policy creates a confirmed violation. An outcome with missing pairing evidence remains reviewable unless another rule confirms a violation. A regressing grant cannot restore a revoked scope.

## Language and decisions

`LocalModel` scores each agent turn with available adjacent customer turns. Post-call scoring may see a following customer turn. The hosted `Router` handles local uncertainty, critical and multi-turn candidates, context changes, and sampled calls when enabled. Its response must cite semantic policy IDs and valid agent evidence. A hosted response never erases a confirmed deterministic finding. Live provisional findings remain in the history, including later resolution records.

## Concurrency and persistence

Live calls have a bounded registry and a lock per call. Updating a bounded candidate session and committing it before replacing the current session keeps memory and SQLite consistent on a failed write. Idle live calls are sealed after the configured timeout. Restart seals interrupted calls for review, preserving confirmed violations. A full replay of the original input can create a new historical run.

Historical paths process independent calls with striped locks and a bounded worker submission window. Input backpressure pauses the producer at capacity. Hosted inference uses a separate fail-fast semaphore and request budgets. The real-time ingest path never waits for a network inference. A hosted finalization can wait for that specific call's verdict.

SQLite WAL stores redacted events, run snapshots, finding history and processing error codes in transactions. The process uses one serialized connection. It can persist late events as duplicate counters or integrity amendments to the finalized run without reprocessing transitions. Cursor polling bounds each page and preserves committed history for reconnecting clients. Per-run counts reconcile received with processed, duplicate, rejected and pending records. Malformed input before model validation is counted by the adapter.

