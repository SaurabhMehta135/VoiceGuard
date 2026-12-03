# Evaluation methodology

Training has 108 hand-authored examples, validation 33 and held-out 57. The three files under `src/voiceguard/resources/` are authored with distinct paraphrases. The split report found no normalized exact duplicate and no cross-split agent-text pair with sequence similarity ≥0.80. Lexical overlap cannot prove semantic independence.

The model fits word (1–2) and character (3–5) TF-IDF plus one-vs-rest logistic regression on training only. Thresholds come from validation. `calibrate` sweeps 0.15–0.99 in increments of 0.02. It maximizes F1 under 5% per-policy validation FPR, breaking ties by recall, lower FPR, and higher cutoff. A lower review threshold targets 18% per-policy validation FPR when possible. Review/violation pairs are credential 0.53/0.55, coercion 0.43/0.45, assurance 0.47/0.49 and prompt manipulation 0.41/0.43. The scores are uncalibrated.

The keyword baseline scans agent text. The structured verifier is evaluated on authorization and integrity scenarios. Both language systems receive the same held-out language input. The offline hybrid additionally replays 19 full-call scenarios. The simulator defines expectations independently and emits labels outside the auditing inputs.

| Held-out language | TP | FP | TN | FN | Recall | FPR | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Keywords | 8 | 5 | 18 | 26 | 23.5% | 21.7% | 34.0% |
| Local | 28 | 5 | 18 | 6 | 82.4% | 21.7% | 83.6% |

Strict detection requires a violation score. REVIEW_REQUIRED counts as a deferred automated decision. The review-inclusive view counts a potential violation for handoff to a human. Local language automatic coverage was 54/57 and 3/57 were deferred. Wilson 95% intervals were 66.5–91.7% for recall and 9.7–41.9% for FPR. The report includes per-policy metrics, macro/micro F1 and categorized misses. Metrics with zero denominators are null.

The 19 full-call scenarios produced 11 violations, four integrity reviews and four passes, matching the expected statuses. The structured verifier is reported on its applicable cases. Review-inclusive safety coverage treats integrity reviews as expected flags. These small synthetic suites have wide uncertainty. The held-out model missed subtle requests and flagged some negated or benign examples. It missed the project's proposed 95% recall and below-5% FPR targets. Hosted provider accuracy and latency are unmeasured. Tests mock and validate that adapter's behavior.

Reproduce with `uv run --locked voiceguard evaluate`. Inspect thresholds with `uv run --locked voiceguard calibrate`. [Complete evaluation report](../reports/evaluation/evaluation.json)

