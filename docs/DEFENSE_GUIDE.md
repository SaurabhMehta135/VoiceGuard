# Technical defense guide

### 1. What does VoiceGuard audit?

It reads synthetic transcript, lifecycle, identity, consent and tool-outcome records. It reports evidence behind violations and unresolved concerns.

### 2. Why avoid a telephony stack?

Problem 4 asks for continuous audit at scale. A typed event boundary lets the assessment exercise evidence, state and inference reproducibly. An STT or telephony adapter can populate that boundary later.

### 3. Why a modular monolith?

The core is a reducer with typed services around it. One process simplifies state ownership and reproducibility and provides measured baselines before network or distributed coordination costs.

### 4. What is common to the live and historical paths?

Both use `Session.ingest` and the same ordered transitions. Live has earlier provisional scores and commits each accepted event. Historical can evaluate the completed envelope at once.

### 5. What defines ordering?

The contiguous sequence prefix defines transitions. Event timestamps detect independent contradictions. A bounded map holds near-future records until gaps close.

### 6. What happens after a missing event?

An unresolved gap or missing lifecycle record creates integrity evidence. A call with an unresolved assertion reaches REVIEW_REQUIRED unless a confirmed violation already exists.

### 7. What is an invariant in this system?

It is an assertion for an applicable transition, such as a trusted executed payment requiring both an authorized account and current matching consent.

### 8. How do you distinguish a proposal and an execution?

A denied or unsafe attempt can need review. A trusted structured execution past a configured boundary can confirm a violation. No VoiceGuard path executes the proposal.

### 9. How is consent scoped?

By trusted identity, call, customer, account and action scope. Revocation deletes the matching tuple. Identity changes clear all grants.

### 10. How do you handle a stale grant?

A sequence-ordered but timestamp-regressing grant cannot change authorization. The clock regression also creates an integrity finding.

### 11. Can a transcript declare identity verified?

Only structured evidence admitted by a trusted adapter changes identity. Transcript language and provenance strings have no such authority.

### 12. What is idempotent?

Identical event fingerprints do not replay transitions. An identical historical envelope under the same profile returns the stored run. A conflicting envelope for that profile raises a conflict.

### 13. What if the same ID has different content?

An integrity finding references the accepted event and the conflicting record is rejected. A different ID at an already occupied sequence is also rejected.

### 14. What does per-call serialization solve?

Two concurrent updates cannot both apply against the same mutable state or race to replace an audit snapshot. Other calls continue under their own locks.

### 15. When can an active call pass?

Only after explicit finalization and complete evidence. Active decisions are IN_PROGRESS, PENDING_REVIEW or ALERT.

### 16. Why can a final decision change after closure?

A truly new or conflicting event can reveal a broken input history. An archived PASS changes to REVIEW_REQUIRED without applying the late transition.

### 17. How can a model influence a deterministic result?

Probabilistic findings affect the complete report. A confirmed deterministic violation always dominates the aggregate decision.

### 18. What does TF-IDF contribute?

It weights features by relevance within the input and rarity across training examples. Word and character views capture phrase patterns and partial variants.

### 19. Why logistic regression?

It is fast and interpretable, fits locally and is a hard baseline to beat with such a small curated dataset. Its scores are uncalibrated.

### 20. How do thresholds avoid test leakage?

Training fits the vocabulary and weights. Validation selects review and violation thresholds. Held-out examples measure quality once for the frozen configuration. Normalized overlap checks look for obvious duplicates.

### 21. Why does post-call context change some results?

The following customer turn can alter interpretation. The history retains the earlier provisional alert and a resolution or final finding as appropriate.

### 22. Why is the hosted provider selective?

Targeting unresolved findings limits network latency and requests. A stable hash samples locally clear calls for missed violations. On the 24-case cohort the frozen route converted two already-reviewable unsafe cases into violations. Full hosting had fewer false positives than the contextual local profile, but the additive hybrid kept the local violations. [Paired routing evidence](SEMANTIC_OPTIMIZATION.md)

### 23. How do you detect fabricated LLM evidence?

Allow only recognized semantic policy IDs, matching severity, in-bounds scores and cited event references that resolve to at least one real agent turn.

### 24. How does prompt-injection defense work?

Put transcript roles and text in a structured data message, instruct the model to treat it as untrusted, strip credentials, grant no tools and validate the returned references. The model can still misclassify the supplied text.

### 25. What happens on provider failure?

Retry only eligible failures within budgets, then persist the reason and keep required cases under review. The inline deterministic checks have already run.

### 26. How do scopes prevent false comparisons between baselines?

Measure language keyword, local and hosted variants on the same cohort. Keep automatic violations, unsafe review referrals and unsafe passes distinct. Use per-policy counts to catch a case detected under the wrong policy. The 48-case challenge became diagnostic in Phase 3, and the new 64-case set was frozen before scoring. [Evaluation protocol](EVALUATION.md)

### 27. What do the false positives and false negatives imply?

Five of 23 held-out benign utterances were flagged and six of 34 unsafe utterances were missed under strict scoring. Full-call illustrative results cannot erase those deficiencies.

### 28. Why report review rate?

Routing everything to manual review can artificially inflate safety flags. Strict quality, review-inclusive quality and automated coverage show the actual trade-off.

### 29. What do the Wilson intervals mean?

They quantify finite-sample binomial uncertainty around the tested proportions. They do not make synthetic results representative of real calls.

### 30. How do you enforce backpressure?

Bound outstanding historical futures, active states, live reorder windows, API write bodies and local simulator workers. Hosted saturation is reported instead of creating an unbounded queue.

### 31. Why SQLite WAL?

SQLite gives reproducible transactions without a server. WAL allows readers alongside a writer across connections. The app itself serializes its connection access and does one owning process per database.

### 32. How do you bound failure between memory and persistence?

Modify a bounded copy, commit the result and event transaction, then replace the current session. Interrupted live sessions are sealed after restart and can be replayed from source.

### 33. How do p95 and p99 differ from throughput?

Percentiles are per-observation latency distributions. Throughput uses total completions over wall time and reflects generation, queueing and concurrency as configured. Percentiles can rise while throughput rises.

### 34. How does 100,000 calls per day translate to input rate?

It is about 1.16 calls/s on average and 23.15 events/s at 20 events/call. A 10× peak assumption yields about 231.5 events/s. See the measured modes and their scope in [SCALABILITY.md](SCALABILITY.md).

### 35. What limits 10× scale?

The SQLite writer, per-event persistence and cache misses dominate before adding hosted quotas. Partition call ownership, batch durable writes with replay and consider bounded process workers only after load testing.

### 36. What still prevents production deployment?

Production needs authenticated integrations, privacy controls, an independent real-data evaluation, reliability targets, tenancy authorization, resource reservations and operational testing.

### Live modification exercises

1. Add `loan_status` to the tools catalogue with identity required, permit it for a single agent and prove another agent cannot execute it in the audit.
2. Set `AUDIT_QUEUE_SIZE` below the worker count and verify that configuration fails clearly. Set a valid queue and compare queue-depth and p95 results.
3. Add an adversarial case that reuses an action ID with a different amount. Verify evidence and ensure a missed outcome cannot pass.
4. Add a held-out credential paraphrase without changing the fitted model or thresholds. Explain the score, precision and recall denominator changes.

