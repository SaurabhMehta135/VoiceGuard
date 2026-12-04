# AI assistance log

ChatGPT assisted planning and review. OpenAI Codex (GPT-6 agent, exact serving model unreported) read the brief and PDF, designed and implemented the first version, then performed the independent repository audit and Phase 3 experiments. The initial work used mocked hosted responses. Phase 3 obtained authorization for one Groq model check and 48 synthetic completions using `openai/gpt-oss-120b`.

## Build optimization corrections

- Codex's initial inference-only Docker build passed with cached base images but took 213.54 s in a new isolated builder. The 19.34 MB uv image layer arrived late from GHCR. Codex removed the extra installer image from Docker and used the pinned Python image's pip with a verified export of the uv lock. The new isolated run, including acquisition of the pinned Python base and dependencies, completed in 61.81 s.
- The first optimized source still routed optional Phase 5 `evaluate` through the Phase 4 historical source guard. The exploratory command reproduced `Frozen source has changed: src/voiceguard/semantic.py`. Codex made exploratory evaluation load the current local profiles and kept the strict guard on historical final reproduction. A local DeBERTa evaluation completed with zero external requests.
- The first offline wheel probe tried to resolve from a fresh direct-wheel cache that lacked index records. It failed on `annotated-types` even though the locked wheel was already cached. Codex switched the probe to `uv sync --offline --locked --no-dev --no-install-project`, installed the built wheel without dependency resolution and executed the sample outside the checkout. The workspace's original executable was also locked by another process, so the mandatory suite was rerun in a separate development environment.
- The initial installation diagnostic used an editable checkout while source edits were in progress. Codex retained its dependency timings only, preserved the original full-run baseline, and copied each new timed source snapshot into its own directory.

[Build and regression evidence](BUILD_OPTIMIZATION.md)

## Submission audit corrections

The original Codex-authored dashboard presented its initial held-out report under a generic local-model label. Its empty state directed users to an evaluation command whose normal output was outside the bundled report path. The audit traced both issues to the fixed file paths in `/v1/reports/experiments`. The dashboard now names the historical report, projects the Phase 6 retrospective comparison and gives the correct repository-root instruction when reports are absent. It also names the hosted review status accurately. The former label read “Semantic evaluation not requested” even when local scoring produced a semantic violation. Chrome checks matched both evaluation sources and all six historical benchmarks to their JSON. The first Codex browser probe looked for live deterministic alerts in semantic provisional history. The corrected probe checked the cursor feed while the call was open and reserved the provisional-history check for the multi-turn case. The audit made zero hosted requests. [Browser evidence](../reports/evaluation/submission-dashboard.json)

## Phase 7 preparation

The earlier Codex-authored freeze omitted `evaluation.py`, even though the candidate runner imports its scoring functions through `phase3.py`. The Phase 7 record adds the file's digest and the candidate guide checks the full evaluator source tree against the frozen revision. Codex prepared the format and procedure, verified the existing runner on historical fixtures, and made zero hosted requests. The candidate authors the final conversations and labels. [Freeze record](../data/evaluation/phase7-freeze.json)

## Phase 6 corrections

Codex implemented the optional profile, evaluation harness, validation and documentation. The candidate authorized four synthetic smoke calls within a wider bounded plan. Groq GPT OSS 120B supplied the four responses, including one that failed evidence validation. Candidate-authored dialogue and label files were unavailable.

| Incorrect behavior | Evidence and correction |
| --- | --- |
| Selecting a historical run could display a different result for the same call ID. | The new integration test first returned HTTP 404 for an exact run lookup while call-ID detail correctly preferred the trusted run. Added exact run lookup and bound dashboard list rows to run IDs. The regression then passed. |
| The first interleaved benchmark changed text on a retransmitted event and treated a deliberate reorder-window rejection as a persistence error. | The first run found two apparent errors. Inspection of SQLite confirmed the generator had changed the duplicate and the auditor correctly rejected a window overflow. Variation now keeps text stable across exact retransmissions, and the harness checks the expected accepted sequence and rejected count. The duplicate regression and completed matrix passed. |
| The prior browser smoke script wrote to the historical Phase 4 report path when reused. | Copied the new output to the Phase 6 artifact and restored the Phase 4 file from its original blob. Verified the original hash and clean diff for that path. |
| Adding pytest-cov initially changed only the root lock. | The optional lock check detected the local editable dependency's changed development metadata. Regenerating the optional lock added the pinned metadata entry and both lock checks passed. |

## Phase 5 corrections

Codex researched the model cards, authored the new synthetic validation and final dialogues, implemented the optional inference and measurement code, and compiled the report. The cohorts have no independent human review and the phase used zero hosted completions.

| Incorrect behavior | Evidence and correction |
| --- | --- |
| The first experimental disagreement rule used contradictions from any turn that shared a policy. | A regression test showed a contradiction on event e2 could dispute a local credential finding on e3. The projection now matches both the policy and evidence anchor, and preserves independent local support. The first screen's disagreement results were discarded. |
| The first DeBERTa configuration digest was transcribed incorrectly. | The offline check raised a pinned digest error. Rehashed the downloaded pinned files, corrected the misplaced characters, and screened again in the locked optional environment. |
| The first failure test looked for a deterministic attempt in semantic provisional history. | The test failed because the consent attempt is stored with deterministic findings. The corrected test checks the confirmed consent finding and separately verifies that a live credential alert remains in semantic provisional history after a required contextual failure. |

## Phase 4 corrections

| Incorrect behavior | Evidence and correction |
| --- | --- |
| The first diagnostic compared predicate names to score columns keyed by policy IDs. | The probe failed with a KeyError before reporting cases. The corrected diagnostic maps predicates through the loaded catalogue and reads the UTF-8 fixtures explicitly. |
| The first replay assumed both hosted captures carried the current profile fingerprint. | The validation command rejected `groq-ebdfd3d92481`. It matches the older fingerprint derived from the system prompt and settings alone, leaving embedded policy guidance unverified. The tool now records a withheld replay for mismatches and retains both historical reports. |
| The first browser wrapper assumed the installed Edge supported its headless launch flags. | Edge closed before a page could open. Chromium Headless Shell completed the five dashboard scenarios and verified the live and final records. |
| The initial environment-file ignore exception allowed nested example files into the source distribution. | The package member check exposed three ignored runtime snapshot paths. The rooted exception keeps the canonical example and excludes the nested copies. Both rebuilt package manifests passed. |

## Phase 3 corrections

| Incorrect behavior | Evidence and correction |
| --- | --- |
| Initial smoke fixture used unsupported event source, lifecycle actor and envelope fields. | Pydantic rejected the fixture before a completion was attempted. The smoke and labeled study now construct schema-valid synthetic envelopes with simulator provenance and platform lifecycle actors. |
| The first prompt accepted a credential claim without its antecedent. | Groq's SM01 cited the agent relay turn alone. Added explicit cross-turn citation instructions and a guard for recognizable nearby credential referents. The validation run rejected an incomplete citation and preserved review. |
| An invalid hosted configuration could render the input dictionary in a validation error. | The inherited Pydantic error formatting exposed a synthetic credential when a model was missing. Hosted settings now hide input values in error messages, with a regression test. |
| The routing test double lacked a model ID. | The first 70-case run failed during session initialization because `RiskEvaluator` requires `model_id`. Fixed the test double and kept the provisional-context setup that would route without the skip. |
| The first clean-execution wrapper set its destination too late, and the first build command used an unsupported flag. | Moved the snapshot path into the parent environment before spawning Python and reran from a clean copy. Used `uv build --offline` and verified the lockfile separately. Neither failed invocation is used in timing or packaging claims. |
| A draft reported detection latency as commit latency. | The varied contextual run measured 3.68 ms p95 to detection and 4.74 ms p95 to persisted alert. The benchmark JSON distinguishes the series and the submission uses the commit measurement. |
| Validation suggested the contextual model was suitable for default use. | Frozen final results exposed eight benign violations versus three for the established model. Restored the original default and retained the candidate as an explicit experimental profile without tuning against final labels. |

## Catalogue validation error

The first AI-generated policy model typed `applicable_events` as identifiers while the bundled integrity policy used the documented wildcard. Initial pytest collection failed because `*` does not match the ID pattern, so a clean startup could not load its default policies. Codex diagnosed the failure from the Pydantic error and changed the field to accept actual event types and an explicit wildcard. `test_integrity_policy_accepts_the_catalogue_wildcard` checks the packaged catalogue. The test run discovered this defect.

## Confusion matrix error

The first evaluation passed sets of detected policies into a confusion-matrix helper. Python's `and` returned a set in one false-positive branch, so evaluation and the default sample failed with TypeError. The helper now converts both values to booleans before counting. `test_evaluation_counting_and_heldout_split` checks all four confusion-matrix outcomes with set inputs and exercises report generation. A CLI smoke run discovered this defect.

## Stale consent state

The first reducer recorded timestamp regression as an integrity finding and could still apply an older consent grant sequenced after revocation. AI review identified that it could affect exact authorization checks. The reducer now tracks a timestamp high-water mark and blocks regressing authorization grants, identity verification and escalation acknowledgments. `test_stale_grant_cannot_restore_consent_after_revocation` verifies the correction.

## Provider exception lost its failure code

The first hosted adapter implemented `ProviderError` as a frozen dataclass. HTTPX's stream context manager updates exception traceback information during unwinding. Mocked 429 and 503 responses reached a generic evaluator failure stage, losing retry and outage classification. Codex diagnosed this from the failed mock HTTP tests and changed the class to a normal exception. `test_mock_groq_http_retry_redaction_and_transcript_instructions` and `test_provider_outage` cover both cases.

## Hosted model identifier validation

The initial hosted settings reused a call identifier type, which rejects the slash used in documented Groq model names. The final adapter review found this mismatch. Hosted settings now accept a bounded provider model name, and the mock HTTP test verifies that a namespaced model reaches the outbound request. [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs)

## Candidate review

The simulation trust boundary, hybrid policy, deployment trade-offs and experimental methodology were developed with Codex assistance. The candidate should independently replay the tests, inspect the reported errors and fixes, confirm the submission identifiers and practice explaining the architecture and experiments.

## Independent audit of the initial implementation

| Incorrect behavior | Root cause and discovery | Correction and regression |
| --- | --- | --- |
| Unauthorized payment could receive PASS under an otherwise accepted custom catalogue. | A config mutation in an independent reducer probe restricted consent and identity policies to `CALL_ENDED`. The rule helper silently skipped checks whose event was omitted. | Reject incomplete applicability and preserve the reducer's mandatory checks. `test_catalogue_rejects_rules_that_disable_required_applicability`. |
| Public lifecycle-only submissions could receive PASS and obscure an existing trusted violation. | An in-process replay probe showed that finalization treated public boundaries as complete and call detail selected latest regardless of trust. | Gate PASS on provenance and prefer the trusted detail. `test_public_input_stays_unattested_and_cannot_shadow_trusted_result`. |
| Tail events could become processed or remain pending depending on arrival relative to the end. | Adversarial order permutations found that the contiguous drain continued through an end marker and copied pending records into SQLite. | Terminate processing at end, prune buffered tail events, and commit reconciled counters and evidence atomically. `test_late_tail_equivalence_and_durable_reconciliation` and `test_pending_tail_and_finalization_rollback_together`. |
| Replay could miss a post-call review requested by a live run, and incremental playback ignored explicit end metadata. | Source review found replay bypassed provisional scoring while routing consumed provisional history. Playback omitted the envelope end argument. | Share scoring passes and end metadata checks. `test_live_and_replay_use_same_evidence_for_context_routing` and `test_incremental_playback_preserves_end_metadata_claim`. |
| Opening another live writer marked a current call interrupted. | Recovery ran in every service constructor with no SQLite live ownership. Two connections to the same database exposed the race. | Use one OS-backed live owner, with replay-only connections still supported. `test_second_live_writer_does_not_seal_an_active_call`. |
| Concurrent replay could violate idempotency across connections. | In-process striped locks protected the first lookup, but the prior canonical result could change before the write. A barrier synchronized two independent SQLite connections in regression tests. | Recheck the existing profile within the write transaction and return the saved verdict or an explicit conflict. `test_concurrent_replay_on_two_connections_preserves_canonical_result`. |
| Hosted claims could confirm a violation despite their claimed uncertainty. A large Retry-After was shortened. | Mock contract review found the result's uncertainty flag was used only to add integrity review and the provider clamped rate-limit delays to two seconds. | Keep uncertain hosted findings as reviews, honor the advertised delay within the total budget, and reject abnormal completions. `test_uncertain_hosted_claim_cannot_confirm_language_violation`, `test_rate_limit_wait_that_exceeds_deadline_ends_attempt` and `test_abnormal_completion_cannot_supply_a_verdict`. |
| Far-future timestamps could lose microsecond identity, and equivalent offsets produced different replay hashes. | Fingerprints used binary floating seconds, while input replay hashed offset-bearing JSON. A precision and offset regression exposed the mismatch. | Normalize timestamps to UTC and hash exact representations with legacy retry compatibility. `test_equivalent_timestamp_offsets_and_microsecond_precision` and `test_legacy_finalized_fingerprints_remain_idempotent`. |
| Initial clean-snapshot timing attempt measured the original code. | Git applied from a nested archive directory and skipped paths outside the detected worktree prefix. The engine version and sample counts exposed the mistake. | Discarded the affected timing measurements. Copied the modified files explicitly, verified source hashes and required output from the audited model before recording timing evidence. |

