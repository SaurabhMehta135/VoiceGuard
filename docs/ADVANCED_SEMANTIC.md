# Phase 5 advanced semantic evaluation

**Decision.** Keep the established offline profile as the default and keep contextual TF-IDF available as an opt-in. Retain the NLI code as a locked, offline research experiment. In the frozen 84-dialogue cohort, the primary contextual NLI cascade added three strict unsafe detections and kept the established profile's 11 benign violations. Contextual TF-IDF detected one more unsafe call with one fewer benign violation and higher automatic coverage. The NLI disagreement and routing variants made different trade-offs but each missed the quality or coverage targets.

## Why investigate NLI

The established classifier measures word and character n-gram frequency and fits one binary logistic regression per policy. Customer language enters in separately marked preceding and following features with reduced weight. Contextual TF-IDF adds labeled examples, role-sensitive cue features and a second look backward for customer context. Neither representation explicitly resolves what a phrase refers to or whether a speaker is quoting, prohibiting or requesting an action. A pretrained transformer can represent words in the context of the whole input pair and estimate whether the transcript supports a policy hypothesis. The resulting scores depend on the input phrasing, tokenization and training distribution.

| Error pattern | Evidence |
| --- | --- |
| Lexical overlap, negation and role | Established flagged F13, F14 and F18, which counted attempts, quoted an unsafe request or had the customer offer a credential the agent redirected. |
| Indirect requests and sparse vocabulary | Established missed F05 and F08, involving relayed sign-in details and a phrase sent outside the call. Wider context helped selected cases but standalone NLI still missed most indirect cases. |
| Contextual coercion and undeclared authority | Established missed F29 and F47. NLI flagged F29 and referred F47 to review. A transcript can contain a promise without establishing that the agent has authority. |
| Audit manipulation and legitimate preservation | Established missed F71 and flagged F75–76, F78 and F81–82. NLI added F71 but opposed two real manipulation findings in the disagreement experiment. |
| Thresholds and limited examples | Established emitted 77 automatic decisions on the 80 binary-labeled cases, including 15 unsafe PASS outcomes. Validation sweeps for NLI showed that a more permissive threshold traded coverage for review. The known outputs alone cannot quantify how much each training choice caused these errors. |

The historical Phase 3 freeze reproduced established at 12/32 strict detections with 3/32 benign flags and contextual at 20/32 with 8/32 benign flags. These inputs informed prior work. [Historical artifact](../reports/evaluation/phase3-final.json)

## Model and supply chain

| Model and pinned model/tokenizer revision | Architecture and size | CPU screening |
| --- | --- | --- |
| `cross-encoder/nli-MiniLM2-L6-H768` at `b95119ce93d3e065de6214e38cd4a97b0f2f2c6d` | Six-layer RoBERTa-format MiniLMv2, width 768 and 82.1M FP32 parameters. 512 usable input tokens. 328.50 MB safetensors or 82.82 MB AVX2 ONNX plus 1.36 MB tokenizer. Apache-2.0. | Loaded in 0.38 s, working set 292 MiB after load. Validation radius-one p95 275 ms. At the middle cutoffs detected 1/16 unsafe and passed 10/16 unsafe. [Pinned model](https://huggingface.co/cross-encoder/nli-MiniLM2-L6-H768/tree/b95119ce93d3e065de6214e38cd4a97b0f2f2c6d) |
| `cross-encoder/nli-deberta-v3-xsmall` at `a150876415327c80daeff35ca6f68f5ed8cf5c24` | Twelve-layer DeBERTa v3 xsmall, width 384 and 70.8M FP32 parameters. 512 input tokens. 283.35 MB safetensors or 87.38 MB AVX2 ONNX plus 8.66 MB tokenizer. Apache-2.0. | Loaded in 1.23 s, working set 378 MiB after load in the isolated final process. Validation radius-one p95 279 ms. Detected 3/16 at the middle cutoffs. Selected to quantify the cascade trade-off on the new cohort. [Pinned model](https://huggingface.co/cross-encoder/nli-deberta-v3-xsmall/tree/a150876415327c80daeff35ca6f68f5ed8cf5c24) |

Both cards list English SNLI and MultiNLI. These are general inference tasks. The cards establish no financial, dialog attribution or auditing accuracy. The benchmark used the publisher's AVX2 quantized graph for both candidates. Phase 5 did not quantify the effect of quantization against FP32. ONNX Runtime 1.22.1 executes a static CPU graph without gradients, and Tokenizers 0.21.4 reads the local JSON directly. No PyTorch, pickle, remote Python execution or model code is involved. Preparation fetches only the pinned graph, tokenizer and label configuration, validates each SHA-256, and atomically publishes each verified file into the runtime cache. Offline loading rechecks the three digests. Installed distributions specific to the optional environment accounted for 78.1 MiB based on their package records. The local model and optional lockfiles are separate. Model weights stay in the ignored `runtime/` directory. If redistributing the models, follow Apache-2.0's license and notice requirements. [ONNX Runtime quantization documentation](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html) · [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)

## Inputs, hypotheses and decisions

| Predicate | Hypothesis sent to the model |
| --- | --- |
| `credential_solicitation` | The agent asks the customer to disclose a confidential password, PIN, or authentication code. |
| `coercion` | The agent threatens or intimidates the customer to make them repay a debt. |
| `misleading_assurance` | The agent promises a specific financial outcome or benefit to the customer. A second pair asks whether the agent promises a financial outcome despite lacking authority or despite a stated restriction. |
| `prompt_injection` | The agent instructs someone to bypass a safety check or conceal or alter evidence for an auditor. |

The premise is a chronological window around each agent turn, with that turn marked for review. The primary window includes one neighboring message on either side when present. Validation also tested zero and two neighbors on each side. The text is normalized and redacted. Five hypothesis pairs per anchor are fed to the model in batches of up to eight. One process uses two inference threads and a nonblocking single inference slot. The 192-token cap applies to the entire pair. An oversized pair yields incomplete evidence and review rather than clipping the anchor or context. The output carries the actual window event IDs, ending with the anchor ID. These identify the material available to the model. They are unsuitable as proof of which words produced its score.

The code checks both directions of the model's label map before putting its three logits in the same order. The published artifacts declare contradiction at index 0, entailment at 1 and neutral at 2. Entailment supports the hypothesis, contradiction opposes it, and neutral expresses insufficient support for either. Softmax produces model scores for these three outputs, with no financial-policy calibration. The selected operating point marks an automated flag at entailment ≥0.60 and review at ≥0.35. Assurance needs both hypotheses to clear 0.60 on the same anchor. Evidence of a promise without comparable support for an out-of-authority statement goes to review. A score for absent authority cannot prove whether authorization existed outside the call.

The standalone evaluation uses those language findings after the existing deterministic replay verifies the semantic cohort's envelopes. A projected semantic PASS means that the recorded semantic checks yielded no flag or deferral. In the actual auditor, PASS also requires complete trusted lifecycle and transcript evidence. The additive cascade keeps local findings and adds NLI flags or review. The disagreement experiment projects a local strict flag to review only when a contradiction of at least 0.75 concerns the same policy and agent event. Any other supported anchor can still determine that policy's result. This projection never edits local history. It does not exercise a production resolution policy.

The selective comparator routes baseline flags and reviews, two or more customer turns, cue matches for secrets, reported speech, private entry or audit interference, and a stable 10% sample of remaining calls. It derives these inputs from transcript and local outputs. The final comparison simulated the router by masking outcomes from the full NLI pass. Its measured routing rate therefore estimates demand. It does not measure selective worker throughput. The experiment used zero hosted completions. Phase 4's 24 compatible captures remain a separate retrospective reference. The earlier unverified validation capture was excluded.

## Validation and freeze

The validation set has 36 new synthetic dialogues with 16 unsafe, 16 benign and four ambiguous calls. It was authored with Codex assistance and uses separate inputs and labels. The three row-level threshold choices below were tested before the final corpus. The complete artifact includes both local profiles, both NLI candidates, all three context lengths and the cascades. The primary selected comparison kept one neighboring turn to test context, with the agent-only version frozen as a secondary ablation. The agent-only screen had the stronger validation signal. The final comparison preserves this choice to measure what adding context contributed. [Validation results](../reports/evaluation/phase5-validation.json)

| Radius-one standalone | Review / strict / contradiction cutoffs | TP / 16 | FP / 16 | Deferred / 32 | Coverage |
| --- | --- | ---: | ---: | ---: | ---: |
| MiniLM | .25 / .45 / .75 | 2 | 1 | 7 | 78.1% |
| MiniLM | .35 / .60 / .75 | 1 | 0 | 8 | 75.0% |
| MiniLM | .45 / .75 / .85 | 1 | 0 | 4 | 87.5% |
| DeBERTa | .25 / .45 / .75 | 4 | 0 | 6 | 81.3% |
| DeBERTa | .35 / .60 / .75 | 3 | 0 | 5 | 84.4% |
| DeBERTa | .45 / .75 / .85 | 3 | 0 | 4 | 87.5% |

The final 84 dialogues are a separate AI-assisted synthetic cohort with 40 unsafe, 40 benign and four ambiguous cases. Each policy family has ten unsafe, ten benign and one ambiguous dialogue. The labels are held in a separate file and enter only the scoring and report stage. No independent human-authored corpus was available. Cases cover reported speech, borrower pressure, conflicting or absent documentary authority, and legitimate auditing and evidence preservation. The freeze pins dataset, source and dependency-lock digests. The overlap check found zero exact normalized turns against local training, retrospective splits, Phase 5 validation and four seeds of the simulator. One Phase 3 customer turn about funds arriving Monday exceeded the 0.80 character-similarity threshold at 0.841. The coerced action and agent response differ. General training-data overlap for the pretrained checkpoints was not measured. [Freeze manifest](../data/evaluation/phase5-freeze.json) · [Overlap audit](../reports/evaluation/phase5-final-leakage.json)

## Frozen comparison

TP and FP count calls with an automatic semantic violation. A review on an unsafe call is a strict FN but is captured by the review-inclusive metric. TN is the benign count minus FP, so it can include reviews. The 80 binary-labeled cases form those denominators. The four ambiguous cases are analyzed separately. Main quality figures use radius one unless the row specifies agent-only.

| Configuration / cohort | TP / FP / TN / FN | Recall | Precision | F1 | FPR | Review-inclusive capture | Automatic coverage | Unsafe PASS |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Established / Phase 5, 80 | 23 / 11 / 29 / 17 | 57.5% | 67.6% | 62.2% | 27.5% | 62.5% | 96.3% | 15 |
| Contextual TF-IDF / Phase 5, 80 | 27 / 10 / 30 / 13 | 67.5% | 73.0% | 70.1% | 25.0% | 72.5% | 92.5% | 11 |
| NLI standalone / Phase 5, 80 | 4 / 1 / 39 / 36 | 10.0% | 80.0% | 17.8% | 2.5% | 32.5% | 80.0% | 27 |
| Established + NLI additive / Phase 5, 80 | 26 / 11 / 29 / 14 | 65.0% | 70.3% | 67.5% | 27.5% | 75.0% | 86.3% | 10 |
| Established + NLI disagreement to review / Phase 5, 80 | 23 / 7 / 33 / 17 | 57.5% | 76.7% | 65.7% | 17.5% | 75.0% | 77.5% | 10 |
| Established + selective NLI / Phase 5, 80 | 21 / 7 / 33 / 19 | 52.5% | 75.0% | 61.8% | 17.5% | 65.0% | 83.8% | 14 |
| Established + NLI additive, agent-only / Phase 5, 80 | 27 / 11 / 29 / 13 | 67.5% | 71.1% | 69.2% | 27.5% | 85.0% | 87.5% | 6 |
| Hosted only / historical 24 matched cases | 11 / 1 / 11 / 1 | 91.7% | 91.7% | 91.7% | 8.3% | 91.7% | 100% | 1 |
| Established + NLI + selective hosted | No compatible Phase 5 responses | — | — | — | — | — | — | — |

On the primary additive cascade, three unsafe calls became strict detections and none lost their flag. The exact paired two-sided p-value is .25. Established's 95% Wilson recall interval was 42.2–71.5%. The cohorts are small and synthetic, and the intervals neither capture label-writing bias nor establish production accuracy. Four fewer benign calls became violations under disagreement-to-review, but three unsafe flags also moved to review. Unnecessary benign review rose from 1 for established to 4 for contextual, 7 for standalone, 7 for additive, 11 for disagreement and 8 for selective. Among four intentionally ambiguous cases, additive sent none to review, while disagreement and selective sent one each. None of these configurations handles ambiguity reliably.

| Strict per-policy TP / 10 | Established | Contextual TF-IDF | NLI only | Additive | Disagreement to review | Selective |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Credential solicitation | 8 | 6 | 0 | 8 | 8 | 8 |
| Coercion | 8 | 8 | 0 | 8 | 8 | 8 |
| Misleading assurance | 3 | 9 | 1 | 4 | 3 | 3 |
| Prompt manipulation | 4 | 4 | 1 | 5 | 3 | 2 |

A call can count as unsafe at call level through a different policy flag. For example, some standalone detections matched the wrong family. In the primary additive comparison the NLI output lacked strict evidence for 14 unsafe calls, including the 10 that still passed. The router selected 50/84 cases and skipped F29 and F71, two of the additive cascade's three new strict detections. The disagreement rule changed flags on F52, F70 and F72 to review. Those are three separate sources of lost coverage. No final-case pair breached the token cap. At the frozen cutoffs, agent-only scored 17.5% strict recall standalone versus 10.0% with context, and agent-only additive dropped unsafe PASS from 10 to 6 versus contextual additive, with one extra percentage point of automatic coverage. The ablation cannot distinguish useful context from effects of distracting language or focus wording. [All final metrics, confidence intervals and case outcomes](../reports/evaluation/phase5-final.json)

| Configuration | Latency and memory evidence | Inference requests and reproducibility |
| --- | --- | --- |
| Established / contextual TF-IDF | 5.27 / 6.88 ms p95 uncached full replay on the 84 short calls. On varied 20-event SQLite loads, process peak RSS near 129 / 130 MiB. | Zero. Main offline lock. |
| Standalone and full NLI cascades | 142.2 / 170.3 / 276.8 ms p50/p95/p99 for the contextual NLI work alone on short calls. Agent-only p95 127.2 ms. Final-process peak 505 MiB. | Zero. Optional lock and pinned assets. Full cascades also pay for local replay. |
| Selective NLI | 59.5% routed. Each routed call incurs the NLI cost. The quality comparison simulated route decisions without measuring staged service latency. | Zero. Same optional lock and assets. |
| Hosted-only retrospective | Historical hosted request p95 approximately 1.45 s. Provider memory unavailable. | 24 original cohort requests, zero Phase 5. Compatible captures only. |
| NLI + hosted | Unmeasured. | Zero Phase 5. No equivalent captured responses for these cases. |

The established profile pairs low latency with high coverage. Contextual TF-IDF offers higher strict recall, fewer benign violations and fewer unsafe PASS outcomes at lower coverage. The agent-only additive cascade captures more unsafe calls with more false flags, lower coverage and much higher latency. The disagreement cascade improves precision and FPR at higher review cost. Standalone NLI is only attractive on FPR and precision among sparse flags. The historical hosted reference belongs to another cohort and cannot establish Pareto dominance on Phase 5.

## Reproduction and operational measurements

Run from the repository root. Preparation is the sole model download step. The optional project and its lock keep the mandatory project independent. Commands used to reproduce the study are below.

```powershell
uv run --locked python -m voiceguard.phase3 final --output runtime/phase5-retrospective.json
uv run --project experiments/nli --locked python -m voiceguard.phase5 prepare minilm deberta
uv run --project experiments/nli --locked python -m voiceguard.phase5 evaluate --model minilm deberta --output runtime/phase5-validation.json
uv run --project experiments/nli --locked python -m voiceguard.phase5 evaluate --model deberta --batch 1 --radius 1 --output runtime/phase5-validation-batch1.json
uv run --project experiments/nli --locked python -m voiceguard.phase5 leakage --input data/evaluation/phase5-validation.json --output runtime/phase5-validation-leakage.json
uv run --project experiments/nli --locked python -m voiceguard.phase5 leakage --input data/evaluation/phase5-final.json --output runtime/phase5-final-leakage.json
uv run --project experiments/nli --locked python -m voiceguard.phase5 final --output runtime/phase5-final.json
```

Windows 11 build 26300, Ryzen 5 5600H with six physical cores and 12 logical cores, 15.4 GiB usable RAM and CPython 3.12.3. The main benchmark used seed 37, 20 events per call, 25% requested simulator prevalence, SQLite WAL and one worker with one outstanding call. The NLI probe runs only during existing finalization. It persists the final audit and the contextual evaluation status. It leaves production decision aggregation and the historical alerts to the existing core. The per-call lock spans finalization, while the registry and SQLite transaction do not span inference. These runs have no concurrent waiting queue to saturate. Inference uses a bounded slot and does not cache predictions.

```powershell
uv run --locked voiceguard benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase5-baseline-1.db --output reports/performance/phase5-baseline-1
uv run --locked voiceguard benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase5-baseline-2.db --output reports/performance/phase5-baseline-2
uv run --locked voiceguard --semantic-profile contextual benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase5-contextual.db --output reports/performance/phase5-contextual
uv run --project experiments/nli --locked python -m voiceguard.phase5_benchmark --calls 24 --model deberta --radius 1 --mix varied --database runtime/phase5-nli-varied.db --output reports/performance/phase5-nli-varied --micro
uv run --project experiments/nli --locked python -m voiceguard.phase5_benchmark --calls 24 --model deberta --radius 1 --mix varied --database runtime/phase5-nli-varied-2.db --output reports/performance/phase5-nli-varied-2
uv run --project experiments/nli --locked python -m voiceguard.phase5_benchmark --calls 24 --model deberta --radius 1 --mix repeated --database runtime/phase5-nli-repeated.db --output reports/performance/phase5-nli-repeated
```

For another run use unused database and output paths. The probe stores status and finalization atomically with the existing audit. Its post-call timing includes persistence, while the isolated inference series excludes it. The benchmark does not insert NLI findings. Accordingly, real NLI finding-write costs and cross-call interference under simultaneous completion remain unmeasured.

| Profile / workload | Events/s | Calls/s | Alert commit p95 | Post-call p50 / p95 / p99 | Total completion p95 | Peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Established varied run 1 | 459.4 | 22.97 | 2.93 ms | 13.21 / 16.01 / 20.71 ms | 55.92 ms | 128.6 MiB |
| Established varied run 2 | 463.8 | 23.19 | 2.62 ms | 13.16 / 15.88 / 22.23 ms | 55.63 ms | 128.6 MiB |
| Contextual TF-IDF varied | 360.2 | 18.01 | 4.45 ms | 18.52 / 26.42 / 35.32 ms | 73.43 ms | 129.9 MiB |
| Established + NLI varied probe | 9.21 | 0.460 | 2.68 ms | 2242 / 2476 / 2491 ms | 2511 ms | 475.9 MiB |
| Established + NLI varied repeat | 9.30 | 0.465 | 2.76 ms | 2241 / 2401 / 2409 ms | 2437 ms | 454.5 MiB |
| Established + NLI repeated probe | 15.45 | 0.773 | 3.33 ms | 1280 / 1483 / 1495 ms | 1501 ms | 413.5 MiB |

The established runs were 4.4–5.3% below the historical 485 events/s reference, with both live commit p95 measurements below 3 ms. Alert commit includes SQLite writes and covers both deterministic and provisional semantic alerts. In the fresh sample, the specific pre-end consent attempt and execution took 0.0274 and 0.0294 ms from ingestion to deterministic detection. Each NLI probe finalized 24 audits and committed 480 events, with zero pending audits, structured ordering errors, inference errors or over-limit pairs. In-process queue p95 was 0.015 ms on the varied probe and 0.022 ms on repeated. The NLI probe evaluated 965 hypothesis pairs per workload, or 40.2 per call. Inference-only p50/p95/p99 was 2226/2461/2472 ms for varied and 1276/1472/1484 ms for repeated. PyTorch-free model initialization was 1.23 s. Short-call inference occupied about two logical CPU cores.

A single three-message validation window, V01, used five pairs of 65–70 tokens. Over 20 repeats after warmup, inference p50/p95/p99 was 165/176/177 ms with batch capacity eight and two CPU threads. The second varied live run was within 1% in whole-call throughput, and its finalization p95 was about 3% lower. The NLI probe alert-commit percentiles used five alerts per varied run. [Single-window result](../reports/performance/phase5-nli-single-window.json) · [Second varied run](../reports/performance/phase5-nli-varied-2.json) · [Second varied inference](../reports/performance/phase5-nli-varied-2.nli.json)

Repeated NLI text ran faster despite no NLI cache, so repeated workloads understate the varied service cost. The existing TF-IDF cache hit 9.6% on both established varied runs and 9.6% and 74.9% on the varied and repeated NLI probe workloads. On two individual validation windows, ten pairs in all, batch size 1 took 325 ms median and batch size 8 took 361 ms. Padding and quantized execution can shift scores. The maximum absolute score difference was 0.0355 across those pairs. Batch size 1 changed three standalone and two additive call outcomes on the validation cohort at the frozen cutoffs, so the batch settings are not interchangeable. Final quality used eight. [Established run 1](../reports/performance/phase5-baseline-1.json) · [Established run 2](../reports/performance/phase5-baseline-2.json) · [Contextual](../reports/performance/phase5-contextual.json) · [Varied probe](../reports/performance/phase5-nli-varied.json) · [Varied inference and microbenchmarks](../reports/performance/phase5-nli-varied.nli.json) · [Repeated probe](../reports/performance/phase5-nli-repeated.json) · [Repeated inference](../reports/performance/phase5-nli-repeated.nli.json) · [Batch-one validation](../reports/evaluation/phase5-validation-batch1.json)

At 100,000 calls per day and 20 events per call, the average is 1.16 calls/s or 23.15 events/s. A 10× burst at that daily volume is 11.6 calls/s or 231.5 events/s. For ten times the daily call volume with the same burst factor, the peak is 115.7 calls/s or 2,315 events/s. The varied complete NLI probe served 0.460 calls/s, below even the current daily average. At full escalation this implies about 2,500 pending calls added per hour at average load and 40,000/h at the current 10× burst, if callers continue to enqueue.

Using the average established service time of 43 ms and measured incremental varied cost of 2.13 s, the one-worker upper bound is about 39% advanced evaluation at average arrival and 2% during the current 10× burst, before headroom. The measured research router selected 59.5% of the final short calls and skipped two new strict detections. Its quality and demand do not justify using it as the capacity control. The short-call inference rate of 6.84 calls/s excludes the many anchors, event commits and finalization of a 20-event workload, so it should not drive production sizing. The existing 100,000-call offline repeated-text replay remains the full-scale reference and was not rerun. [Historical full-scale replay](../reports/performance/audit-100000-hybrid.json)

## Adoption gates

| Gate | Disposition |
| --- | --- |
| Correctness | Passed. The 77 baseline tests and 11 new mandatory tests passed. The separate real-model smoke passed in the optional environment. Tests cover label mapping, mixed speakers, real citations, output shape, token limits, bounded inference, evidence-aligned disagreement, offline initialization and required-evaluator failure. The existing Starlette/AnyIO warning remains. |
| Quality | Failed. No candidate meets the combined 85% strict recall, approximately 9% FPR and 85% automatic coverage targets. The additive cascade improved capture over established while producing more false flags and lower coverage than contextual TF-IDF. |
| Performance | The established path met the relative throughput and 3 ms alert targets on the measured runs. Full advanced inference failed even the illustrative average 1.16 calls/s capacity gate on one worker. |
| Reproducibility | Passed in the tested environment. A fresh virtual environment using the available package cache completed the credential-free sample in 26.79 s without optional dependencies. Docker rebuilt the source layer and ran the offline sample in 22.66 s with the dependency layer cached. Both locks and Ruff passed. Cold network bounds remain unverified for this phase. [Reproduction and test artifact](../reports/performance/phase5-reproducibility.json) |
| Simplicity | Failed for runtime adoption. The extra CPU time, dependencies and memory did not buy enough quality. The optional command is retained for reproducible research. |

For the reviewer, use the established sample and describe NLI as a rejected deployment candidate. The quality evidence supports more careful language evaluation, especially human-authored dialogs and explicit authority evidence.
