# Scalability and benchmark results

## Phase 6 interleaved live bursts

The paced SQLite live test exercised up to 128 overlapping calls. It achieved 220–223 events/s at a target of 231 and showed bounded backpressure at a target of 450. A separate simulated-provider run exercised outages, two-slot contention and request-budget exhaustion while other calls committed deterministic alerts. [Workload, commands and measurements](CONCURRENT_LOAD_TESTING.md) · [Hosted cost and capacity](HOSTED_PRIMARY_EVALUATION.md#cost-and-capacity)

## Phase 5 CPU experiment

The focused live comparison repeats the established 250-call varied workload and measures the cost of a bounded post-call NLI probe on both repeated and varied 20-event calls. The experiment reports alert commit and full finalization separately. The capacity calculation uses whole-call service throughput with SQLite commits. [Commands, environment and Phase 5 measurements](ADVANCED_SEMANTIC.md#reproduction-and-operational-measurements)

## Phase 4 focused regression

Three sequential single-worker runs used Windows 11 build 26300, Ryzen 5 5600H, 12 logical CPUs, 15.4 GiB RAM, CPython 3.12.3 and uv 0.13.7. Each synthetic call had 20 events. The varied generator uses seed 37 and adds synthetic transcript variation. Timings include case generation and exclude model initialization. SQLite live tests use new databases and the real event-by-event commit path. The offline replay has no SQLite writes. Hosted requests were zero.

| Condition | Events | Elapsed | Events/s | p95 call | p95 live alert commit | Peak RSS | Peak queue |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Established, varied offline replay | 20,000 | 14.94 s | 1,338 | 17.22 ms | — | 128.8 MiB | 1 |
| Established, varied live SQLite | 5,000 | 10.31 s | 485 | 52.46 ms | 2.45 ms | 131.4 MiB | 1 |
| Contextual, varied live SQLite | 5,000 | 13.17 s | 380 | 67.89 ms | 3.74 ms | 132.6 MiB | 1 |

Every received event was processed with zero processing errors, gaps or rejects. Benchmark disposition mismatches against the simulator labels were 7/1,000, 5/250 and 58/250 respectively. The models and safety path were unchanged. The comparable Phase 3 live measurements were 468 and 341 events/s with 2.49 and 4.74 ms p95 alert commit. Single-run differences reflect run variability. [Established offline JSON](../reports/performance/phase4-default-1000-varied.json) · [Established live JSON](../reports/performance/phase4-default-250-live-varied.json) · [Contextual live JSON](../reports/performance/phase4-contextual-250-live-varied.json)

```sh
uv run --locked voiceguard benchmark --calls 1000 --mode hybrid --transcript-mix varied --output reports/performance/phase4-default-1000-varied
uv run --locked voiceguard benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase4-default-live.db --output reports/performance/phase4-default-250-live-varied
uv run --locked voiceguard --semantic-profile contextual benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase4-contextual-live.db --output reports/performance/phase4-contextual-250-live-varied
```

Use fresh DB paths and output prefixes for independent reruns. The earlier 100,000-call replay represents repeated text and a warm model cache. No new full-scale replay was needed because Phase 4 leaves runtime scoring, routing and persistence intact. Historical hosted p95 of 1.45 s measures post-call completions on 24 synthetic cases. Default hosted limits are two in-flight requests, two attempts per call including retry, a 12 s deadline and 25 attempts per run. Ingest runs local checks and commits alerts without hosted inference. Finalization can hold that call's lock while waiting for the bounded provider path. For the example 10× workload, the assumed peak is 2,315 events/s, about 4.8× the established live throughput. Batch durability and partitioning would need new measurements. [Historical benchmarks and load model](#phase-3-benchmarks)

At 100,000 calls/day, the mean rate is 1.157 calls/s. With 20 events/call that is about 2 million events/day or 23.15 events/s. A 10× peak multiplier implies 11.57 calls/s and 231.5 events/s. These rates are simulation assumptions. Ten times the daily volume and the same peak multiplier would imply 2,315 events/s at peak.

## Phase 3 benchmarks

Windows 11 build 26300, Ryzen 5 5600H, 12 logical CPUs, 15.4 GiB RAM, CPython 3.12.3, uv 0.13.7. The following single-run measurements use one worker, seed 37, 20 events/call, a 2,048-entry local cache and zero hosted requests. Repeated and varied replay have no persistence and skip provisional semantic scoring. Live runs use fresh SQLite WAL databases with provisional scoring and per-record commits.

| Workload and profile | Calls / events | Seconds | Events/s | Call p95 / p99 ms | Alert commit p95 ms | Peak RSS MiB | Cache hits / lookups |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Small repeated, contextual | 120 / 2,400 | 0.50 | 4,799 | 16.45 / 23.03 | — | 128.5 | 812 / 932 |
| Full repeated, contextual | 100,000 / 2,000,000 | 108.48 | 18,436 | 1.26 / 1.70 | — | 129.4 | 799,680 / 799,961 |
| Varied replay, contextual | 1,000 / 20,000 | 23.33 | 857 | 29.70 / 35.98 | — | 129.9 | 0 / 7,971 |
| Varied live SQLite, contextual | 250 / 5,000 | 14.68 | 341 | 82.35 / 91.88 | 4.74 | 132.2 | 378 / 3,950 |
| Varied live SQLite, established | 250 / 5,000 | 10.69 | 468 | 54.65 / 64.72 | 2.49 | 131.3 | 381 / 3,950 |

Every run reconciled processed events with received events and had zero errors, rejects or pending events. Contextual varied replay disagreed with 194 inherited simulator labels. On varied live the contextual and established profiles disagreed with 58 and five scripted labels, respectively. These changes concern empirical semantic verdicts under added textual variation. They help explain why the experimental model was withheld from default use. The live timer includes SQLite commit for 190 contextual and 101 established alerts. The full contextual replay is slower than the historical repeated replay at 97.88 s and its 99.96% prediction-cache hit rate limits generalization. The historical live result was 397 events/s with 3.12 ms p95 alert commit. One-worker runs reached one outstanding item, their configured queue limit; separate invariant tests exercise bounded concurrent scheduling. [Benchmark artifacts](../reports/performance/)

The candidate was temporarily the default during these measurements. The commands below select the same model and policy explicitly on the final source. Use fresh database paths when repeating.

```sh
uv run --locked voiceguard --semantic-profile contextual benchmark --calls 120 --mode hybrid --output reports/performance/phase3-120-repeated
uv run --locked voiceguard --semantic-profile contextual benchmark --calls 100000 --mode hybrid --output reports/performance/phase3-100000-hybrid
uv run --locked voiceguard --semantic-profile contextual benchmark --calls 1000 --mode hybrid --transcript-mix varied --output reports/performance/phase3-1000-varied
uv run --locked voiceguard --semantic-profile contextual benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase3-live-varied-250.db --output reports/performance/phase3-250-live-varied
uv run --locked voiceguard benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase3-default-live-varied-250.db --output reports/performance/phase3-default-250-live-varied
```

For the 24 hosted final cases, network and adapter latency reached 0.93 s p50 and 1.45 s p95. The 24 responses used 26,313 reported tokens in total. At the illustrative 100,000 calls/day workload, routing 5% would require 5,000 calls/day before adding uncertainty referrals or retries. The documented Groq free-tier example for this model is 1,000 requests/day and 8,000 tokens/minute, with organization-specific limits. A quota-sized deployment also needs to account for bounded finalization concurrency and reviewer capacity. Deterministic live alerts do not wait for these requests. [Paired hosted study](SEMANTIC_OPTIMIZATION.md) · [Groq rate limits](https://console.groq.com/docs/rate-limits)

The fresh local snapshot, with a new virtual environment and uv cache disabled, installed and ran the default sample in 54.57 s. Running the final source in the existing environment took 8.19 s. Both runs used no provider credential and produced a compliant PASS and a consent VIOLATION during the unsafe call. Lock verification and an offline wheel and sdist build passed. Docker figures below are historical. Cold execution time depends on package and image availability. [Phase 3 reproduction evidence](../reports/performance/phase3-reproducibility.json)

## Independent audit runs

Windows 11 build 26300, Ryzen 5 5600H, 12 logical CPUs, 15.4 GiB RAM, CPython 3.12.3 and uv 0.13.7. Each command used the lockfile, one worker, seed 37, 20 events/call and zero hosted requests. Observed results are single-run workstation measurements.

| Workload | Calls / events | Seconds | Events/s | Call p95 / p99 ms | Peak RSS MiB | Prediction cache hits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Repeated-text hybrid replay | 100,000 / 2,000,000 | 97.88 | 20,432 | 0.96 / 1.19 | 126.7 | 799,816 / 799,961 |
| Varied-text hybrid replay | 1,000 / 20,000 | 23.06 | 867 | 27.51 / 31.56 | 127.1 | 0 / 7,971 |
| Repeated-text live SQLite | 500 / 10,000 | 7.37 | 1,357 | 21.65 / 31.78 | 128.0 | 7,790 / 7,940 |
| Varied-text live SQLite | 250 / 5,000 | 12.59 | 397 | 62.45 / 65.60 | 129.3 | 381 / 3,950 |

The full-scale run processed all 2,000,000 events with zero errors, rejects, gaps or duplicate records. Both varied runs also reconciled event accounting. Seven of 1,000 varied replay calls and five of 250 varied live calls differed from the scripted decision. The varied workload adds seeded combinations of conversational detail to the original scenarios. It tests lexical and cache sensitivity with synthetic text and inherited labels.

| Component | Hybrid replay | Live SQLite |
| --- | --- | --- |
| Generation and validation | Included in throughput. Typed Pydantic construction for base fixtures. Excludes wire parsing and network. | Same. |
| State reconstruction, deterministic verification and findings | Included. Shared session reducer with integrity checks. | Included. Adds copy-on-write and the normal per-call service locks. |
| Semantic inference and finalization | Includes local post-call scoring. Provisional scoring is disabled in this throughput mode. | Includes local provisional and final scoring. |
| Database persistence | Disabled for these replay runs. The separate historical persisted replay committed once per call. | SQLite WAL with synchronous NORMAL. Start, each event, and finalization persist independently. |
| Queueing and error handling | Bounded submission. Queue latency begins after the input is generated. Exceptions abort with a failure report. | Same, with per-call live intake and recovery controls. |
| Reports and logging | Model fit, CSV/JSON artifact generation, network telemetry and application logging are outside the timed worker loop. | Same. No dashboard polling or serving. |

The live run timed from entering event ingestion to a committed result for every newly emitted finding. Repeated text produced 214 samples, with p95 0.86 ms and p99 3.08 ms. Varied text produced 101 samples, with p95 3.12 ms and p99 10.75 ms. The timer excludes source delay, audio, HTTP, browser polling, notification delivery and external reviewers. It measures auditor-to-SQLite latency for emitted alerts, which says nothing about detection accuracy on missed alerts.

Each latency series retains at most 10,000 seeded reservoir samples. RSS includes the model, bounded contexts, sampler and queue. The persisted history grows on disk. The full replay's 99.98% cache hit rate makes it a repeated-fixture benchmark. The varied live run sustained 19.85 calls/s against the illustrative 11.57 calls/s peak. At the hypothetical 10× scale, its 397 events/s is below the 2,315 events/s target. Neither run establishes production capacity or an availability guarantee.

```sh
uv run --locked voiceguard benchmark --calls 100000 --mode hybrid --output reports/performance/audit-100000-hybrid
uv run --locked voiceguard benchmark --calls 1000 --mode hybrid --transcript-mix varied --output reports/performance/audit-1000-varied
uv run --locked voiceguard benchmark --calls 500 --mode live --prevalence 0.25 --database runtime/audit-live-500.db --output reports/performance/audit-500-live
uv run --locked voiceguard benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/audit-live-varied-250.db --output reports/performance/audit-250-live-varied
```

Use a fresh database path for latency comparisons. [Full replay](../reports/performance/audit-100000-hybrid.json) · [Varied replay](../reports/performance/audit-1000-varied.json) · [Live repeated](../reports/performance/audit-500-live.json) · [Live varied](../reports/performance/audit-250-live-varied.json)

## Clean and cached sample execution

The audit used a clean archive of the original Git snapshot with hash-verified copies of the revised sources, Dockerfile and frozen challenge set. Each run finished with the current model's measured output and had no hosted credentials. Local runs used CPython 3.12.3 and uv 0.13.7. Docker Engine 29.10.1 and Compose 5.8.1 used the pinned Linux Python 3.12.12 runtime. Docker base image layers were available locally.

| Configuration | Wall seconds |
| --- | ---: |
| Fresh local environment with uv cache disabled | 72.72 |
| Same local environment, cached | 8.98 |
| Docker with a new dependency layer and downloaded wheels | 99.15 |
| Docker with cached layers | 11.45 |
| Docker forced rebuild after initial and warm runs | 48.33 |
| Final source after replay transaction fix, cached Docker dependencies and fresh volume | 40.44 |

The original 212.7-second forced build spent about 178 seconds preparing dependencies. The current image preserves the separate locked dependency layer and mounts the uv package cache during builds. In this audit, the normal layer miss spent 85.50 seconds preparing dependencies, and the forced `--no-cache` run fetched wheels again and spent 24.34 seconds preparing packages. Download time varied across runs. The final-source follow-up rebuilt the application layer, reused the dependency layer and initialized a new SQLite volume. These runs stayed within 180 seconds on this host. A machine that must pull base images or fetch packages over a slower connection can exceed the cutoff. [Commands, environment and timing evidence](../reports/performance/reproducibility-audit.json) · [Docker build caching](https://docs.docker.com/build/cache/optimize/)

## Historical Windows benchmark matrix

AMD Ryzen 5 5600H, 12 logical CPUs, 15.4 GiB visible RAM, Windows 11, CPython 3.12.3 and the pinned dependency lock. The seed was 37, the generated violation prevalence was 0.12 and calls had 20 events. The displayed p95 and p99 clock each call from submission to completion. Throughput includes generation of typed inputs. The measured p95/p99 excludes input generation before submission. Preprocessing/model initialization is recorded separately. Hosted inference was disabled.

| Mode | Calls | Seconds | Calls/s | Events/s | p95 ms | p99 ms | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Structured, 1 worker | 10,000 | 6.09 | 1,641.0 | 32,819 | 0.61 | 0.75 | 123.7 |
| Structured, 4 workers / 32 outstanding | 10,000 | 7.17 | 1,394.8 | 27,897 | 10.03 | 15.17 | 125.2 |
| Hybrid, batch replay | 10,000 | 9.80 | 1,020.6 | 20,412 | 1.06 | 1.37 | 125.9 |
| Hybrid, SQLite WAL result and event transaction per call | 10,000 | 26.10 | 383.1 | 7,663 | 2.58 | 32.11 | 129.3 |
| Hybrid, incremental checks with already typed events | 1,000 | 1.50 | 668.6 | 13,371 | 2.99 | 7.00 | 123.6 |
| Hybrid, context cache disabled | 1,000 | 13.90 | 71.9 | 1,438 | 16.90 | 23.64 | 124.1 |
| Hybrid, full-volume local replay | 100,000 | 98.60 | 1,014.2 | 20,284 | 1.13 | 1.35 | 144.2 |

The 100,000-call run processed all 2,000,000 events with zero failed, rejected or pending events. Its p95 is for the worker's local audit path, including bounded dispatch and final scoring. The replay uses repeated short synthetic texts and a bounded cache. The persisted run commits a call at a time. The incremental benchmark clocks ingestion to finding creation in the local core and sees about 0.08 ms p95 among emitted alerts. It excludes audio, network, storage, UI polling and any paced telemetry. The actual persisted API path is exercised in integration and browser tests. The benchmark's latency and memory samples use monotonic timers and process RSS polling. All measurements are single runs per listed condition.

## Historical command lines

```sh
uv run --locked voiceguard benchmark --calls 10000 --mode sequential --output reports/performance/10000-structured-sequential
uv run --locked voiceguard benchmark --calls 10000 --mode concurrent --workers 4 --queue 32 --output reports/performance/10000-structured-concurrent
uv run --locked voiceguard benchmark --calls 10000 --mode hybrid --output reports/performance/10000-hybrid
uv run --locked voiceguard benchmark --calls 10000 --mode hybrid --database runtime/benchmark.db --output reports/performance/10000-hybrid-sqlite
uv run --locked voiceguard benchmark --calls 1000 --mode incremental --output reports/performance/1000-incremental
uv run --locked voiceguard benchmark --calls 1000 --mode hybrid --cache-size 0 --output reports/performance/1000-hybrid-uncached
uv run --locked voiceguard benchmark --calls 100000 --mode hybrid --output reports/performance/100000-hybrid
```

Each command writes JSON and CSV. Run them at `b1fd38c` to reproduce the original profiles. [Performance artifacts](../reports/performance/)

The separate end-to-end sample included installation and report generation. A fresh local environment with uv caching disabled took 37.9 s. The first Docker run took 84.4 s. An uncached repeat took 212.7 s, including about 178 s preparing dependencies. The final multi-stage image excludes the build cache, is about 490 MB, and completed the cached build-and-run in 8.5 s. [Sample timing details](../reports/performance/sample-timings.json)

## Bottlenecks and 10× volume

Four threads slowed the CPU-bound structured baseline by about 15% and increased queue latency. Python execution and dispatch overhead limit that workload. A batch transaction per call reduced throughput by about 62% versus the otherwise similar 10,000-call hybrid run. Per-event commits and dashboard aggregations would add further contention. Cacheless language scoring delivered 1,438 events/s, below the 2,315 events/s assumed 10×-volume peak before adding durable writes. Warm repeated phrases materially improve the nominal throughput.

To scale, partition calls by key, keep exact serialization inside each partition, and benchmark bounded process workers on novel text. Batch commits with explicit durability/replay semantics and measure log checkpoint pressure as the database grows. A deployed multi-process or multi-host version needs shared durable ingestion, partition coordination, and storage sized for retention and query load. Quantify hosted routing rate, quotas and reviewer capacity independently. The experiment does not establish production capacity or latency commitments.

