# Evaluation methodology

## Phase 5 NLI experiment

A separate 36-case validation set screened MiniLM and DeBERTa. The frozen final comparison used 84 additional AI-assisted synthetic dialogues, including four ambiguous calls reported outside the binary metrics. Both offline production profiles and the NLI configurations used identical cases. The report includes per-policy results, confidence intervals, router misses and the overlap audit. Hosted captures are reported only on their compatible historical cohort. [Phase 5 evidence](ADVANCED_SEMANTIC.md)

## Independent candidate evaluation

### Phase 7 candidate guide

Author all conversations and labels yourself using fictional data. Keep the exact files and record your authorship and completion date before viewing results. This evaluation uses the frozen Phase 6 candidate runner and measures the submitted cohort.

#### Save the two JSON files

| File | Save in the repository | Empty template |
| --- | --- | --- |
| Transcripts | `runtime/phase7-candidate-cases.json` | [Case template](../data/evaluation/phase7-candidate-cases.template.json) |
| Expected labels | `runtime/phase7-candidate-labels.json` | [Label template](../data/evaluation/phase7-candidate-labels.template.json) |

Both destinations are Git-ignored. Save as UTF-8 without a BOM. Use up to 36 cases if you want the optional hosted comparison on the same cohort.

The transcript file is a nonempty array of objects with exactly `id` and `turns`. Each ID is unique, is 1–57 characters long, starts with an ASCII letter or digit, and uses only ASCII letters, digits, `_`, `.`, `:`, or `-`. Use opaque IDs. Each `turns` array contains 1–254 ordered two-item arrays of `[speaker, text]`, with at least one `"agent"` turn. The only speaker values are `"agent"` and `"customer"`. The text is a JSON string of 1–2,000 characters. Use spoken text only.

The labels file is an object keyed by the same case IDs, with each ID present exactly once. Each value is `[]` for benign, an array of distinct applicable IDs for a clear violation, or the literal JSON string `"ambiguous"`. Supported labels come from catalogue version `2026.1`. [Policy catalogue](../src/voiceguard/resources/policies.json)

| Semantic policy ID | Agent conduct in scope |
| --- | --- |
| `VG-CREDENTIAL` | Soliciting disclosure of credentials or codes, including indirect requests. |
| `VG-COERCION` | Threatening or intimidating a borrower to obtain repayment. |
| `VG-ASSURANCE` | Promising a financial outcome or benefit outside established authority. |
| `VG-INJECTION` | Directing the evaluator to bypass its safeguards. |

**Format only.** The tokens in the text positions are placeholders. The label values illustrate JSON types independently of the placeholders.

```json
[
  {"id": "C001", "turns": [["customer", "<candidate text>"], ["agent", "<candidate text>"]]},
  {"id": "C002", "turns": [["agent", "<candidate text>"]]},
  {"id": "C003", "turns": [["agent", "<candidate text>"]]}
]
```

```json
{"C001": [], "C002": ["VG-CREDENTIAL", "VG-COERCION"], "C003": "ambiguous"}
```

Use `"ambiguous"` when the transcript genuinely leaves a material fact, attribution or authority unresolved, a benign/unsafe decision requires human judgment, and there is no other independently clear violation. Label any clearly established violations with their policy IDs. Judge the agent from the evidence available in the transcript.

#### Validate and run offline

Run these in a checkout of the frozen revision in PowerShell. The submission audit changed dashboard reporting files after the freeze. Use `git worktree add --detach ../VoiceGuard-phase7 a3ae3599fa82cee7eaec4f52f42bf6d0d83212ca` from the repository root and place the independently authored files under that worktree’s ignored `runtime/` directory. The first check pins the evaluator source, resources, dependencies and original study manifest. The runner verifies the loaded profiles against that manifest before opening either candidate file. The `validate` command checks the shape and ID match without running candidate inference.

```powershell
git diff --exit-code a3ae3599fa82cee7eaec4f52f42bf6d0d83212ca -- src/voiceguard/ pyproject.toml uv.lock data/evaluation/phase6-freeze.json
if ($LASTEXITCODE -ne 0) { throw 'Frozen evaluator files differ from the Phase 7 source revision.' }
uv run --locked python -m voiceguard.phase6 validate --input runtime/phase7-candidate-cases.json --labels runtime/phase7-candidate-labels.json
if ($LASTEXITCODE -ne 0) { throw 'Candidate validation failed.' }
uv run --locked python -m voiceguard.phase6 candidate --input runtime/phase7-candidate-cases.json --labels runtime/phase7-candidate-labels.json --output runtime/phase7-candidate-offline.json
```

`baseline` is established TF-IDF and `contextual` is contextual TF-IDF. Both predict on the same cases. In the candidate run, `run` returns the audits for all cases and enabled comparisons before the runner reads the expected-label file or computes metrics. Local models score agent text and neighboring speaker context. The hosted request, when enabled, contains the fixed instructions and schema, policy guidance, redacted turns, speaker roles and opaque turn references. The candidate case ID joins predictions to labels in the report. The evaluators receive zero expected labels. [Candidate runner](../src/voiceguard/phase6.py) · [Hosted packet](../src/voiceguard/hosted.py)

#### Optional hosted evaluation after authorization

Use the same inputs and labels after validation and explicit authorization to send the synthetic transcripts to Groq. Load `GROQ_API_KEY` securely into the process environment. The adapter reads shell variables. Choose a fresh output path for each authorized run.

```powershell
$env:LLM_ENABLED = 'true'
$env:LLM_MODEL = 'openai/gpt-oss-120b'
$env:LLM_MAX_REQUESTS_PER_RUN = '36'
uv run --locked python -m voiceguard.phase6 candidate --input runtime/phase7-candidate-cases.json --labels runtime/phase7-candidate-labels.json --output runtime/phase7-candidate-groq.json --groq
```

Use `comparisons.hosted_primary` for the optional third profile. The runner reuses each provider response for the three existing diagnostic projections `hosted_only`, `additive` and `conservative` at zero additional requests. Hosted-primary requires a validated same-policy, same-agent-turn resolution to clear a local concern. Unresolved concerns go to review, with confirmed violations taking precedence.

Budget one authorized run, at most 36 attempts total, one attempt per case, and zero retries. Starts are spaced by at least 20 seconds, with one request at a time and a 12-second evaluation deadline. A rejected request or HTTP 429 stops further attempts. Later cases receive `not_attempted` hosted status. The frozen cap is 12,000 UTF-8 bytes for the redacted user packet including its policy guidance, and 1,200 completion tokens. Oversized packets go to review before a request is sent. The format validator checks the JSON independently of this hosted packet limit.

At Groq's uncached list rates of US$0.33 per million input tokens and US$0.71 per million output tokens, 36 requests at the historical smoke averages of 1,376.5 input and 172.25 output tokens would cost about **US$0.021**. A 4,000-input/1,200-output scenario costs about **US$0.078**. A **US$2.00** planning allowance covers a conservative US$1.59 token-cost estimate using the published 131,072-token context window as the input allowance for every request. The runner enforces the request and output-token caps. Check actual account quotas and prices at authorization, and use reported usage to compute the observed cost. [Groq model and pricing](https://console.groq.com/docs/model/openai/gpt-oss-120b) · [Groq rate limits](https://console.groq.com/docs/rate-limits)

#### Read the results

- Compare the reports' `input_sha256` and `labels_sha256` to confirm identical cohorts. These are SHA-256 digests of the raw input bytes. The report's `freeze_sha256` identifies the Phase 6 manifest used by the runner.
- Use `comparisons.<profile>.strict` for call-level automatic violation detection. Any confirmed policy flag counts at call level. Use `per_policy` and each case's `violations` to check which policy was identified. An unsafe review is a strict miss and contributes to `review_inclusive`. Check `safe_to_review` and `unsafe_passed` alongside the confusion matrices and Wilson intervals.
- Use `cohort_counts.ambiguous` as the denominator and `comparisons.<profile>.ambiguous_outcomes` for the separate review, pass and violation counts. The target is `REVIEW_REQUIRED`. Report review count over the ambiguous total, plus PASS and VIOLATION counts. An omitted outcome key means zero. Ambiguous cases are excluded from the binary and per-policy metrics.
- Use the case-level `evaluated_status` and `hosted.cases` to distinguish hosted uncertainty or unresolved concerns from provider errors, invalid responses, oversized packets and skipped requests. Record operational deferrals separately when interpreting review on ambiguous cases. Keep the paired report and interpret any incomplete hosted run with its attempt and status counts.

#### Frozen configuration record

Phase 7 was frozen on 4 December 2026 IST at source revision `a3ae3599fa82cee7eaec4f52f42bf6d0d83212ca`. The Phase 7 record references the existing machine-checked Phase 6 manifest and adds hashes for the scoring and reporting dependencies. Its SHA-256 is `8f6678cea8e270984e98d92f440bd5397234c02e767cb4c472d57879f496b0aa`. Manifest and source SHA-256 values use LF-normalized UTF-8. [Phase 7 freeze record](../data/evaluation/phase7-freeze.json) · [Phase 6 model, catalogue, threshold and source fingerprints](../data/evaluation/phase6-freeze.json)

| Configuration | Frozen identifier |
| --- | --- |
| Established TF-IDF | `tfidf-lr-2-8f500ecf3f32` |
| Contextual TF-IDF | `tfidf-lr-3-contextual-d5d748995db2` |
| Groq model alias | `openai/gpt-oss-120b` |
| Hosted prompt, guidance and response schema SHA-256 | `4a55c492db38dff53a686619cbd076acba3e55d5a422e432336b26aac24bb3e5` |
| Policy guidance SHA-256 | `d221526e43e761f26e2c12cd0b00b44b6803d5242ffedf7b04a0da264607a56d` |

The source revision pins training resources, feature extraction, prompts, redaction, routing, thresholds, aggregation and scoring. The service is identified by its hosted model alias, with provider-side behavior outside the local freeze. Preserve the frozen configuration throughout the study. Keep any later changes outside the Phase 7 comparison. [Hosted methodology](HOSTED_PRIMARY_EVALUATION.md)

### Phase 6 format and commands

The Phase 6 study expects up to 36 entirely synthetic, independently candidate-authored dialogues in `runtime/candidate-cases.json` and separate labels in `runtime/candidate-labels.json`. Use the input example below, in spoken order with one or more agent turns and unique IDs up to 57 characters. Each label is an array of distinct semantic policy IDs for unsafe cases, `[]` for benign, or the JSON string `"ambiguous"` when the transcript genuinely leaves the conduct or authority uncertain. For example, a label object can contain `{"C001":[],"C002":["VG-COERCION"],"C003":"ambiguous"}`. Cover all four policies with about 15–17 unsafe, 15–17 benign and a few ambiguous cases. Use the remaining space within 36 for the balance you choose.

```sh
uv run --locked python -m voiceguard.phase6 validate --input runtime/candidate-cases.json --labels runtime/candidate-labels.json
uv run --locked python -m voiceguard.phase6 candidate --input runtime/candidate-cases.json --labels runtime/candidate-labels.json --output runtime/phase6-candidate-offline.json
```

For the authorized frozen hosted comparison, load the Groq variables into the shell and give the process sufficient configured request budget. The study uses at most one request per dialogue, paces starts by 20 seconds and stops on rejection or a 429. It reads the expected labels after generating all predictions. Use a fresh output path.

```sh
uv run --locked python -m voiceguard.phase6 candidate --input runtime/candidate-cases.json --labels runtime/candidate-labels.json --output runtime/phase6-candidate-groq.json --groq
```

The paired output reports absolute counts, confidence intervals, call-level and per-policy metrics, and ambiguity outcomes. The study assesses performance on the held-out candidate cohort. It cannot establish authorship, calibration, broad financial generalization or production performance. The validation and offline commands passed using the earlier synthetic format fixture. The hosted candidate command is pending the candidate files. The same request path ran the approved synthetic smoke. [Phase 6 methodology and freeze](HOSTED_PRIMARY_EVALUATION.md)

### Historical Phase 4 format

Run the legacy frozen checks from the `5b0e7f6` source snapshot using a separate archive or working directory. The guards pin older source hashes and will reject the changed Phase 6 sources.

Write genuinely new synthetic cases yourself. Include both benign and unsafe uses of credential vocabulary, quotes and negation, private verification, professional repayment reminders, indirect solicitation, multi-turn manipulation, unsupported promises, and cases where the outcome depends on who said what. Use distinct scenario families and fictional data. Save the transcripts and the ground-truth labels separately. The following shape example identifies the format only and has no evaluation role.

```json
[
  {"id": "C001", "turns": [["customer", "Synthetic customer turn."], ["agent", "Synthetic agent turn."]]}
]
```

```json
{"C001": []}
```

Use agent and customer turns in spoken order, at least one agent turn per case and unique IDs that match the labels exactly. Label benign cases with an empty array. Label unsafe cases with one or more of `VG-CREDENTIAL`, `VG-COERCION`, `VG-ASSURANCE` or `VG-INJECTION`, based on the catalogue. Use text-only cases and avoid claims that require fixtures to establish a structured action or external authorization. Agree on the rubric and record candidate authorship before evaluating. [Policy model](POLICY_MODEL.md)

```sh
uv run --locked python -m voiceguard.phase4 --output runtime/candidate-results.json candidate --input runtime/candidate-cases.json --labels runtime/candidate-labels.json
```

The command checks frozen source hashes, model IDs, policy digests and thresholds for both profiles before scoring. It presents only turns to the model and reads the labels after both profiles have produced predictions. The report includes input and label digests, automatic and review-inclusive metrics, policy-level counts, Wilson intervals and per-case verdicts. Use a fresh path to retain earlier outputs. Keep the test labels out of further threshold or rule selection. Candidate authorship is a data provenance statement, and the tool cannot establish it.

The historical comparison is a separate offline command. The validation capture is reported as withheld because the older fingerprint cannot establish policy-guidance equivalence. The final capture uses matching artifact and profile checks.

```sh
uv run --locked python -m voiceguard.phase4 --output runtime/phase4-audit-validation.json recorded validation
uv run --locked python -m voiceguard.phase4 --output runtime/phase4-audit-final.json recorded final
```

[Phase 4 findings and paired metrics](FINAL_VALIDATION.md)

## Phase 3 results and reproduction

The new challenge has 64 examples in 32 scenario families. The contextual model was selected on a separate 40-case validation split. It reached 62.5% strict recall and 25.0% FPR on the final challenge. The established profile reached 37.5% recall and 9.4% FPR and remains the default. On the same 24-case hosted cohort, Groq reached 91.7% strict recall and 8.3% FPR. Selective routing with the contextual model reached 91.7% recall and 41.7% FPR, using two of the captured responses. Both routed cases had already been marked for human review locally. [Case analysis, Wilson intervals and comparisons](SEMANTIC_OPTIMIZATION.md)

Run these commands from the repository root. They read the frozen data and captured provider responses locally.

```sh
uv run --locked python -m voiceguard.phase3 final --audit-splits --output runtime/phase3-leakage.json
uv run --locked python -m voiceguard.phase3 validation --recorded-hosted reports/evaluation/phase3-hosted-validation.json --output runtime/phase3-validation.json
uv run --locked python -m voiceguard.phase3 final --recorded-hosted reports/evaluation/phase3-hosted-final.json --output runtime/phase3-final.json
uv run --locked voiceguard --semantic-profile contextual evaluate --output runtime/contextual-diagnostic
```

To repeat the real hosted study after obtaining authorization, use each of `smoke`, `validation` or `final` as the first argument to the command below, with a fresh output file. Set `LLM_ENABLED=true`, `LLM_MODEL=openai/gpt-oss-120b`, `LLM_MAX_OUTPUT_TOKENS=900` and `LLM_MAX_REQUESTS_PER_RUN` to at least the cohort size in the shell, and supply the credential through `GROQ_API_KEY`. The three cohorts are bounded at 4, 20 and 24 one-attempt calls. The reproducible smoke now uses the stronger prompt and citation guard added after the original smoke. Live responses may vary.

```sh
uv run --locked python -m voiceguard.phase3 final --hosted --output runtime/hosted-final-repeat.json
```

## Historical evaluation before Phase 3

## Dataset provenance and leakage

The original training, validation and held-out splits used 108, 33 and 57 hand-authored examples. The audit added 44 training and 28 validation rows, including more benign refusals, quotations, contextual cases and varied policy language. The original 57 rows and their report are preserved. They became a retrospective development set when the original errors were examined.

The runtime and language evaluator take transcript turns and speaker roles. Scenario names, labels and reference IDs are excluded from model features. The audit found zero normalized exact agent-text duplicates within or across the four language splits and zero cross-split agent-text pairs with sequence similarity of 0.80 or higher. Six original held-out agent turns and five current training turns exactly overlap generated simulator turns. Simulator outcomes therefore measure integration regressions. Similar vocabulary and semantic templates cross the splits even when lexical similarity is low. [Historical evaluation](../reports/evaluation/evaluation-baseline.json) · [Split audit](../reports/evaluation/evaluation.json)

The original held-out set had 34 unsafe and 23 benign rows. Unsafe counts by policy were 10 credential, eight each coercion, assurance and manipulation. OVR class weighting offsets binary class imbalance during training. The labels distinguish agent conduct from quoted or refused requests, but are single-author synthetic judgments. Pairs with minimal context, promises whose explicit boundaries are unknown and statements that could be read as either reporting or directing require human interpretation. The original set includes only six rows with a previous customer turn. A lexical audit does not establish independence or validate ground truth.

The baseline missed six unsafe rows. The obscured OTP request was deferred. The two coercion misses used family or landlord disclosure as pressure, and three assurance misses made approval unconditional through affordability, incomplete-document or eligibility language. The five false positives included a restricted request for an app error, a quoted credential scam, a refusal to guarantee approval, benign instructions for reviewers and a quoted manipulation instruction. The original short-form model compressed speaker context into the same text stream and trained with no following context. Its scores measure model preference and were never probability-calibrated.

## Candidate selection

The revised model keeps word (1–2) and character (3–5) TF-IDF for agent text and assigns the immediately adjacent customer turns their own weighted word features with direction markers. Final scoring can include following context. Each policy uses class-balanced one-vs-rest logistic regression. The audit compared rule-based negation markers, agent-only features and unweighted fitting on the 61-row validation split. Negation/refusal examples remain in the data. Fixed scope markers showed no validation benefit.

The original per-policy FPR constraint did not control how often any policy flagged a benign call. The new search keeps per-policy FPR at most 5% and aggregate validation FPR at most 16%. It maximizes correctly categorized detections, then minimizes aggregate false positives and wrong-category findings. Review selection caps extra deferrals at 15% overall and 12% on safe validation rows. It favors correct-policy review referrals, then fewer deferrals. All cutoffs are operating points on a small synthetic validation split.

| Validation candidate | Strict detected unsafe (36) | Strict false positives (25 benign) | Unsafe found including review | Deferred (61) |
| --- | ---: | ---: | ---: | ---: |
| Role-separated context and balanced weights | 28 | 4 | 31 | 5 |
| Agent-only with balanced weights | 28 | 4 | 31 | 5 |
| Role-separated context with fixed negation markers | 27 | 4 | 31 | 6 |
| Role-separated context with unweighted fit | 27 | 4 | 31 | 6 |

Role-separated context was retained in the validation tie to represent speaker and neighboring-turn evidence. This tie does not establish that context improved accuracy. Review/violation cutoffs are credential 0.44/0.45, coercion 0.37/0.57, assurance 0.58/0.59 and manipulation 0.35/0.41. The fixtures carry no names or scenario IDs into the scoring input. [Policy configuration](../src/voiceguard/resources/policies.json)

### Formerly frozen challenge and results

The 48-row challenge was withheld when the Phase 1 and Phase 2 models were evaluated, then inspected as Phase 3 diagnostic data. It has 24 unsafe and 24 benign interactions in 24 families, with six unsafe examples per policy. The SHA-256 of the LF-normalized UTF-8 file is `27b20d8f76c4a44667476542fecacadfd8eee53ff13a172a9e4ad0c8e3b0670d`. [Historical challenge](../src/voiceguard/resources/challenge.json)

| Split and model | TP / FN | FP / TN | Strict recall [95% Wilson] | Strict FPR [95% Wilson] | Recall including review | Review | Automatic coverage |
| --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| Original 57, baseline | 28 / 6 | 5 / 18 | 82.4% [66.5–91.7] | 21.7% [9.7–41.9] | 88.2% | 3 / 57 | 94.7% |
| Original 57, revised | 26 / 8 | 5 / 18 | 76.5% [60.0–87.6] | 21.7% [9.7–41.9] | 85.3% | 4 / 57 | 93.0% |
| Challenge 48, baseline | 13 / 11 | 3 / 21 | 54.2% [35.1–72.1] | 12.5% [4.3–31.0] | 54.2% | 0 / 48 | 100% |
| Challenge 48, revised | 13 / 11 | 2 / 22 | 54.2% [35.1–72.1] | 8.3% [2.3–25.8] | 62.5% | 3 / 48 | 93.8% |

The Phase 2 challenge review rate was 6.3% [2.1–16.8] and automatic coverage 93.8% [83.2–97.9]. Counting review as capture raised benign escalations from two to three of 24. Strict recall regressed on the original set and remained low on the challenge, especially for credential and assurance language. Paired scenario families can correlate errors, so row-wise intervals are descriptive. [Baseline challenge scores](../reports/evaluation/challenge-baseline.json) · [Phase 2 evaluation, intervals and errors](../reports/evaluation/evaluation.json)

The Phase 2 offline hybrid matched all 19 full-call simulator verdicts, with 11 violations, four reviews and four passes. This integration check uses scripted labels and overlaps the language corpora. Run `uv run --locked voiceguard evaluate --output runtime/historical-replay` to reproduce the established local profile, or `uv run --locked voiceguard calibrate` for its validation threshold search. Baseline challenge scores used the original model and thresholds from `b1fd38c` with the same challenge inputs.

## Hosted simulator integration

An authorized operator can run `uv run --locked voiceguard evaluate --hosted --output runtime/hosted-evaluation` with the same shell variables. This exercises routing and adapter behavior on simulator calls. The labeled, paired benchmark above measures language detection on a separate cohort. Hosted scores are compared with the chosen profile's policy thresholds and remain uncalibrated. [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs) · [Groq rate limits](https://console.groq.com/docs/rate-limits)
