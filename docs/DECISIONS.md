# Engineering decisions

1. Use one modular Python process. It keeps the call trace auditable and the sample reproducible.
2. Use one ordered state machine in both modes. Mode-specific transport and semantic context do not change structured rules.
3. Bind trust at ingestion. Text and source labels describe events without conferring authority.
4. Use exact predicates for permissions and consent. Use a local learned model for cases that need language interpretation.
5. Route to a hosted model selectively. Timing, privacy, rate limits and evidence validation are part of the interface.
6. Use SQLite WAL while there is one owning process. Candidate snapshots protect memory consistency when storage fails.
7. Poll persisted alerts by cursor. The dashboard can reconnect without a per-client queue.
8. Keep the simulation scoped to auditable transcript and tool events. The exercise uses no external voice or banking infrastructure.

