# Scalability and benchmark results

At 100,000 calls/day, the mean rate is 1.157 calls/s. With 20 events/call that is about 2 million events/day or 23.15 events/s. A 10× peak multiplier implies 11.57 calls/s and 231.5 events/s. These rates are simulation assumptions. Ten times the daily volume and the same peak multiplier would imply 2,315 events/s at peak.

## Windows benchmark matrix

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

## Reproduction

```sh
uv run --locked voiceguard benchmark --calls 10000 --mode sequential --output reports/performance/10000-structured-sequential
uv run --locked voiceguard benchmark --calls 10000 --mode concurrent --workers 4 --queue 32 --output reports/performance/10000-structured-concurrent
uv run --locked voiceguard benchmark --calls 10000 --mode hybrid --output reports/performance/10000-hybrid
uv run --locked voiceguard benchmark --calls 10000 --mode hybrid --database runtime/benchmark.db --output reports/performance/10000-hybrid-sqlite
uv run --locked voiceguard benchmark --calls 1000 --mode incremental --output reports/performance/1000-incremental
uv run --locked voiceguard benchmark --calls 1000 --mode hybrid --cache-size 0 --output reports/performance/1000-hybrid-uncached
uv run --locked voiceguard benchmark --calls 100000 --mode hybrid --output reports/performance/100000-hybrid
```

Each command writes JSON and CSV. Use a fresh database path when comparing absolute storage throughput. [Performance artifacts](../reports/performance/)

The separate end-to-end sample included installation and report generation. A fresh local environment with uv caching disabled took 37.9 s. The first Docker run took 84.4 s. An uncached repeat took 212.7 s, including about 178 s preparing dependencies. The final multi-stage image excludes the build cache, is about 490 MB, and completed the cached build-and-run in 8.5 s. [Sample timing details](../reports/performance/sample-timings.json)

## Bottlenecks and 10× volume

Four threads slowed the CPU-bound structured baseline by about 15% and increased queue latency. Python execution and dispatch overhead limit that workload. A batch transaction per call reduced throughput by about 62% versus the otherwise similar 10,000-call hybrid run. Per-event commits and dashboard aggregations would add further contention. Cacheless language scoring delivered 1,438 events/s, below the 2,315 events/s assumed 10×-volume peak before adding durable writes. Warm repeated phrases materially improve the nominal throughput.

To scale, partition calls by key, keep exact serialization inside each partition, and benchmark bounded process workers on novel text. Batch commits with explicit durability/replay semantics and measure log checkpoint pressure as the database grows. A deployed multi-process or multi-host version needs shared durable ingestion, partition coordination, and storage sized for retention and query load. Quantify hosted routing rate, quotas and reviewer capacity independently. The experiment does not establish production capacity or latency commitments.

