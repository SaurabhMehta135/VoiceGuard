# Evaluation methodology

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

## Frozen challenge and results

The 48-row challenge was authored and frozen before scoring either model on it. It covers 24 unsafe and 24 benign interactions paired across 24 scenario families, with six unsafe examples per policy. Families include recovery interactions, third-party repayment pressure, refunds and rate commitments, and suppression of audit output. The author knew the policy definitions and wrote synthetic scenarios. Independence here comes from withholding the set from fitting, threshold selection and repeated tuning. The SHA-256 of the LF-normalized UTF-8 file is `27b20d8f76c4a44667476542fecacadfd8eee53ff13a172a9e4ad0c8e3b0670d`. [Frozen challenge](../src/voiceguard/resources/challenge.json)

| Split and model | TP / FN | FP / TN | Strict recall [95% Wilson] | Strict FPR [95% Wilson] | Recall including review | Review | Automatic coverage |
| --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| Original 57, baseline | 28 / 6 | 5 / 18 | 82.4% [66.5–91.7] | 21.7% [9.7–41.9] | 88.2% | 3 / 57 | 94.7% |
| Original 57, revised | 26 / 8 | 5 / 18 | 76.5% [60.0–87.6] | 21.7% [9.7–41.9] | 85.3% | 4 / 57 | 93.0% |
| Challenge 48, baseline | 13 / 11 | 3 / 21 | 54.2% [35.1–72.1] | 12.5% [4.3–31.0] | 54.2% | 0 / 48 | 100% |
| Challenge 48, revised | 13 / 11 | 2 / 22 | 54.2% [35.1–72.1] | 8.3% [2.3–25.8] | 62.5% | 3 / 48 | 93.8% |

The revised challenge review rate was 6.3% [2.1–16.8] and automatic coverage 93.8% [83.2–97.9]. Flagging review alongside strict detections raised challenge false flags from two to three of 24 benign examples. The one-case reduction in automatic false positives has wide intervals. Strict recall regressed on the retrospective set and remains low on the challenge, especially for credential and assurance language. The model missed the proposed 95% recall and below-5% FPR targets. The paired scenario families can correlate errors, so row-wise intervals are descriptive. Actual provider quality remains unmeasured. [Baseline challenge scores](../reports/evaluation/challenge-baseline.json) · [Current evaluation, intervals and errors](../reports/evaluation/evaluation.json)

The revised offline hybrid matched all 19 full-call simulator verdicts, with 11 violations, four reviews and four passes. This result tests paths with scripted ground truth and overlaps the language corpora. Run `uv run --locked voiceguard evaluate` to reproduce current metrics or `uv run --locked voiceguard calibrate` to reproduce validation-only selection. Baseline challenge scores used the original model and thresholds from `b1fd38c` with the same evaluation logic and challenge inputs.

## Hosted evaluation after authorization

Set `LLM_ENABLED=true`, `LLM_MODEL=openai/gpt-oss-20b` or another supported Structured Outputs model, and `GROQ_API_KEY` through the shell environment. Run `uv run --locked voiceguard evaluate --hosted --output runtime/hosted-evaluation`. This separate run sends selected synthetic simulator calls, records attempts/latencies, routing and verdicts in `runtime/hosted-evaluation/evaluation.json`, and leaves the local challenge report static. Compare provider-routed rows with the equivalent offline report and record model, date, quota and scored evidence. The hosted adapter uses the configured local operating thresholds as an uncalibrated heuristic. A selected subset of simulator calls yields routing and integration evidence. Meaningful hosted accuracy requires a larger independently labeled synthetic set. [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs) · [Groq rate limits](https://console.groq.com/docs/rate-limits)
