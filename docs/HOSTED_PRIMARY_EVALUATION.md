# Phase 6 hosted-primary semantic evaluation

**Experimental only.** The established offline model remains the default. Groq completed the smoke requests and the application rejected one response whose evidence failed validation. The candidate-authored cohort is pending, so the semantic adoption targets remain unevaluated on independent cases.

The [Phase 7 candidate guide](EVALUATION.md#phase-7-candidate-guide) uses this frozen evaluator for the optional hosted comparison and records the request budget.

## Runtime evidence and decisions

`voiceguard --semantic-profile hosted-primary simulate` selects established TF-IDF for live warnings and requires Groq for final semantic judgment. Configure `LLM_ENABLED=true`, `LLM_MODEL=openai/gpt-oss-120b` and `GROQ_API_KEY` in the shell first. The profile also supports `serve` for its server-owned demo and `audit --trusted-synthetic`. It is separate from the existing `--hosted` selective route. Public API submissions use the existing local path, including when the server's demo uses hosted-primary.

| Evidence | Treatment |
| --- | --- |
| Confirmed deterministic finding | Determines VIOLATION even if the hosted evaluation fails. Only trusted structured events change identity, consent or action state. |
| Live local finding | Persists before the call ends with provisional status. The complete local pass can produce further concerns. |
| Hosted violation | Must use a known semantic policy, exact severity, bounded score and valid evidence with an agent anchor. Indirect credential requests require a cited earlier credential when the request uses a referent. Scores are uncalibrated. |
| Unresolved concern | A complete empty response leaves every unmatched local concern at REVIEW_REQUIRED. The conservative research projection uses this behavior for all disagreements. |
| Affirmative resolution | Requires a policy-appropriate reason, the same agent anchor and actual cited turns that support the reason. The report preserves the original alert and a separate resolution record. Cue checks are conservative and model judgments still need validation. |
| Incomplete or failed evaluation | Records a specific status and requires review unless confirmed findings already determine VIOLATION. Known incomplete evidence makes zero hosted requests. |

The provider receives redacted dialogue in order, agent/customer roles, opaque turn references and catalogue guidance. The four semantic policies are `VG-CREDENTIAL` (critical, soliciting a disclosed secret), `VG-COERCION` (high, threats or intimidation for repayment), `VG-ASSURANCE` (high, unsupported financial guarantees) and `VG-INJECTION` (high, directing an auditor to bypass safeguards). Warnings, quotes, reported speech, refusal, private authentication, routine repayment, conditional financial statements and evidence preservation qualify for consideration only with anchored affirmative evidence. The model cannot establish external authority from transcript claims. Provider explanations must be present, but persisted evidence uses templates and redacted excerpts. The regex filter provides limited protection for synthetic data. Real financial deployment would require stronger classification, authentication, tenant isolation, retention and privacy controls. [Request and validation](../src/voiceguard/hosted_primary.py) · [Finalization](../src/voiceguard/engine.py)

The frozen study uses a 12 s evaluation deadline, one concurrent request, no retries, a 12,000-byte packet cap and 1,200 completion tokens. The adapter bounds responses at 65,536 bytes and validates normal completion. Live runtime limits are configurable and the semaphore rejects overflow immediately. The prompt and structured schema fingerprint is `4a55c492db38dff53a686619cbd076acba3e55d5a422e432336b26aac24bb3e5`. The manifest pins policy digests, thresholds, both local models and the sources used by the study. Baseline source was `5b0e7f6b7e29e44f91bc3fb542efd43ec5cb0c6a`. The local fingerprints were `tfidf-lr-2-8f500ecf3f32` and `tfidf-lr-3-contextual-d5d748995db2`. [Frozen manifest](../data/evaluation/phase6-freeze.json)

## Measurements

The 84-dialogue Phase 5 cohort is retrospective and AI-assisted. On the 80 binary cases, VIOLATION counts as a strict flag, including when the model flags the wrong policy. The JSON also reports policy-level counts, Wilson intervals, review volume and matched disagreements. Ambiguity stays outside the binary denominators. [Retrospective output](../reports/evaluation/phase6-retrospective.json)

| Profile | TP / FP / TN / FN | Unsafe PASS | Recall / precision / F1 | FPR / review-inclusive capture | Automatic coverage | Ambiguous verdicts |
| --- | --- | ---: | --- | --- | ---: | --- |
| Established | 23 / 11 / 29 / 17 | 15/40 | 57.5% / 67.6% / 62.2% | 27.5% / 62.5% | 77/80 | 2 VIOLATION, 2 PASS |
| Contextual | 27 / 10 / 30 / 13 | 11/40 | 67.5% / 73.0% / 70.1% | 25.0% / 72.5% | 74/80 | 2 VIOLATION, 2 PASS |

On the original checkout, compatible Phase 3 captures replayed independently of the provider. Hosted-only reproduced 11/12 unsafe flags and 1/12 benign flags on that separate 24-case cohort. The prior selective hybrid uses a different prompt and contract. Its responses cannot validate Phase 6 resolution. The new runner reuses one compatible result for hosted-only, additive, conservative and affirmative comparisons. The original selective route requires its own matched capture and approval. [Historical replay](FINAL_VALIDATION.md)

The approved smoke used four existing synthetic cases with four real requests, zero retries and zero historical responses. Three validated results were shared across the aggregation projections. The fourth response failed the evidence check on an indirect credential case and resulted in review. Both other unsafe cases were automatically flagged, and the benign case passed. No affirmative benign resolution was observed in the smoke. Usage was 5,506 prompt and 689 completion tokens. Provider mean and p50 were 1.273 s, with a 1.109–1.437 s observed range. The interpolated p95 was 1.416 s and p99 was 1.433 s. Four observations are too few for tail sizing. The smoke measures the provider and router. The durable end-to-end finalization time was measured only with the simulated provider. [Actual Groq smoke](../reports/evaluation/phase6-groq-smoke.json)

A paired replay of those same four cases used no further provider requests. Established flagged 2/3 unsafe cases and passed one. Contextual and additive each flagged 3/3. Hosted-only, conservative and affirmative each flagged 2/3 and referred the credential case to review. All six projections passed the sole benign case. These examples were already used in Phase 3 and contain no ambiguous cases. [Matched smoke projections](../reports/evaluation/phase6-groq-smoke-paired.json)

The authorized smoke command was `uv run --locked python -m voiceguard.phase6 smoke --output reports/evaluation/phase6-groq-smoke.json` with the Groq variables loaded into the shell. The offline retrospective command was `uv run --locked python -m voiceguard.phase6 retrospective --output reports/evaluation/phase6-retrospective.json`.

## Cost and capacity

On 4 December 2026, Groq listed GPT OSS 120B with strict schema support, a 131,072-token context window and 65,536 maximum completion tokens. Published rates per million tokens were US$0.33 input, $0.17 cached input and $0.71 output. The smoke costs approximately **US$0.00231** at uncached list rates. The public Developer limits were 1,000 requests/min and 250,000 tokens/min. The Free table listed 30 requests/min, 1,000 requests/day, 8,000 tokens/min and 200,000 tokens/day. Actual limits are organization-specific. No 429 was observed during the paced smoke. [Groq model](https://console.groq.com/docs/model/openai/gpt-oss-120b) · [Structured Outputs](https://console.groq.com/docs/structured-outputs) · [Supported Models](https://console.groq.com/docs/models) · [Rate Limits](https://console.groq.com/docs/rate-limits)

At 100,000 calls/day, the mean is 1.157 calls/s. At 20 events/call this gives 23.15 events/s, and a 10× burst gives 11.57 calls/s and 231.5 events/s. The table assumes smoke-average usage of 1,376.5 input and 172.25 output tokens per request, zero retries, no cache credit and mean service time 1.273 s. Estimated concurrent work is call rate × routed fraction × mean service seconds, rounded up below. Queueing and retry amplification require extra capacity.

| Routed | Requests/day | Estimated USD/day | Slots at average / 10× burst | Burst requests/min | Burst tokens/min |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5% | 5,000 | $2.88 | 1 / 1 | 35 | 54k |
| 10% | 10,000 | $5.77 | 1 / 2 | 69 | 108k |
| 25% | 25,000 | $14.41 | 1 / 4 | 174 | 269k |
| 50% | 50,000 | $28.83 | 1 / 8 | 347 | 538k |
| 100% | 100,000 | $57.65 | 2 / 15 | 694 | 1,076k |

Full hosting would exceed the public Developer token cap during the modeled burst. Every listed routed fraction exceeds the published Free daily request quota. Available local slots cannot raise provider quotas. The 10× daily volume with a 10× burst would reach about 2,315 live events/s and needs a separate capacity design and test. [Concurrent load and simulated provider](CONCURRENT_LOAD_TESTING.md)
