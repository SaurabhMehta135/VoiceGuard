# Beginner guide

The credential-free sample is the starting point. Optional hosted-primary sends redacted synthetic calls to Groq during finalization. The dashboard shows provisional alerts as the call runs, then shows the final assessment status and the evidence history. Choose a row in the call list to inspect that exact run, or use the call-ID lookup to find the preferred run for a call. [Hosted study](HOSTED_PRIMARY_EVALUATION.md)

## What VoiceGuard observes

An autonomous voice agent carries on a conversation and may request actions from other services. A transcript is the text spoken by participants. A structured event describes an observable system fact, such as a trusted verifier accepting identity or a tool service reporting execution. In `schemas.py`, a `CallEnvelope` wraps call metadata and an ordered feed of `CallEvent` records.

Real-time auditing evaluates each delivered event while the call is in progress. Post-call auditing checks completeness and scores statements with fuller context. Detection produces evidence. Prevention would have to interpose on the agent or financial tool before a side effect.

## Start and explore

```sh
uv run --locked voiceguard sample
uv run --locked voiceguard simulate --family revoked --delay 0.35
uv run --locked voiceguard serve
```

Read the JSON from the sample. Look for `sequence_number`, `policy_id` and `evidence_event_ids` before looking at the final decision. In the browser at `http://127.0.0.1:8000/`, run **Revoked consent**, then select the call and match the alert to its timeline record. Look at the bundled [policy catalogue](../src/voiceguard/resources/policies.json).

## Follow a normal call through the code

1. `simulator.generate(..., family="normal")` creates the synthetic records and independent expected outcome. The core receives only the envelope.
2. The replay path in `service.Auditor.audit` pins a profile and creates a `Session`. `Session.replay` feeds the same `ingest` method used by live calls.
3. `Session.ingest` computes the identity fingerprint and advances only the next expected sequence. A duplicate with the same content changes counters only. Reapplying the same event without duplicating its effects is idempotency.
4. `Session._process` moves the call to open, binds a trusted customer/account and grants consent for the payment scope. A state machine specifies which states and transitions are valid.
5. `Session._tool_checks` evaluates permission, identity, consent and matching action arguments. An invariant is a condition that should hold for every applicable action. For payment, verified identity and a current matching consent grant are invariants.
6. `Session.finalize` checks the lifecycle and language evidence. `Session.result` aggregates a PASS when complete and clear. `Store.save` stores the redacted events and decision with one transaction.

## Follow a revoked-consent call

1. `service.play` uses `Auditor.start`, `ingest` and `finalize` in that order. CLI `run_live` prints new finding records as they appear.
2. The trusted `CONSENT_REVOKED` event in `Session._process` removes the account and payment-scope tuple.
3. The payment attempt triggers VG-CONSENT before call end. The following trusted execution confirms the violation. An earlier grant is historical evidence, and current state governs the tool.
4. The live write commits the new finding before returning its result. `GET /v1/alerts?after=...` reads the same committed history.
5. Finalization keeps the confirmed finding. The call remains a violation if an evaluator later fails or says it saw no language problem.

## How the language model works

TF-IDF represents words and character fragments as numbers. Terms occurring often in one example but rarely across the training corpus contribute more. Character n-grams preserve some information across spelling changes. Logistic regression learns a weight for each feature. Separate binary classifiers score credential solicitation, coercion, misleading assurance and prompt manipulation. `LocalModel.score` preserves roles and neighboring customer turns. A validation-only search sets the decision thresholds. The scores are uncalibrated.

`Router` can ask a hosted evaluator about an uncertain or sampled synthetic call during finalization. The provider receives redacted role-labeled turns. Pydantic validates types and bounds. Additional checks verify the cited events, semantic policy, severity and some cross-turn credential references. Failed checks leave an unresolved case. To see why valid JSON can still be wrong, examine the hosted false alarm on a benign fallback-sequence warning. [Phase 3 worked examples](SEMANTIC_OPTIMIZATION.md)

Try `uv run --locked voiceguard --semantic-profile contextual sample --output runtime/contextual-sample` to compare the validation-selected experimental model offline. It uses the same authorization rules and improves synthetic recall, with more false alarms. The established profile remains the default. The Phase 3 benchmark puts the two local profiles and the hosted captures on matched cases. [Reproduction commands](EVALUATION.md)

An automatic local semantic violation is a score above the full-call cutoff. Its basis is a model prediction. A trusted unauthorized tool execution violates a concrete precondition in the reducer. In the current runtime, hosted claims can add evidence. They cannot grant permissions or remove a finding. Phase 4 replayed a manual-review alternative on recorded synthetic responses and measured one lost automatic unsafe detection. That rule is confined to the experiment. Follow the multi-turn row in the demo to see provisional and final records side by side. [Demo](DEMO_GUIDE.md) · [Final validation](FINAL_VALIDATION.md)

## Why concurrency stays bounded

Calls own their own state. Live changes to one call use a shared per-call lock. `bounded_map` limits outstanding futures and waits for a result at capacity. That pressure reaches the producer and limits memory usage. Profile-level replay locking and SQLite uniqueness constraints guard retries. A failed transaction leaves the previous live snapshot usable.

## Read and change the evidence

- Run `uv run --locked pytest tests/test_invariants.py -q`. Property tests vary adjacent order and duplication, then compare final structured results against ordered replay.
- Add a tool entry and a permitted agent in `resources/policies.json`. Add an allowed and unauthorized synthetic case to a test. Read its finding's policy and evidence IDs.
- To debug a failing assertion use `uv run --locked pytest -x -vv`. Print the call history as event IDs, kinds and sequences. Inspect the failing event's authorization state before looking at the final aggregate. Keep secrets and unredacted content out of debug output.
- Run `uv run --locked voiceguard benchmark --calls 1000 --mode incremental --output runtime/learning-bench`. Throughput divides completed calls or events by elapsed wall time. p95 is the latency at or below which 95% of observations fell. Compare queue, core, post-call and alert timing as distinct measurements.

## Phase 5 research result

TF-IDF measures how distinctive words and character fragments are. Logistic regression learns which features tend to occur with each policy label. A pretrained transformer uses surrounding language to represent each word, and the NLI experiment asks whether a transcript window supports, opposes or leaves a particular policy claim unresolved. Those scores are model judgments. The shared deterministic state machine still controls identity, consent and tool authorization. [Phase 5 walkthrough](ADVANCED_SEMANTIC.md)

