# Phase 6 concurrent live-load testing

The benchmark opens waves of calls and interleaves event deliveries by position through the live `Auditor` and SQLite WAL. Four event workers share a bounded submission window of 16, and four finalization workers serve completed calls. A barrier between event rounds preserves per-call delivery order, including deliberately reordered fixtures. The producer schedules deliveries against a monotonic clock. A wave waits for finalization before the next starts, so the measurements describe transient bursts.

The synthetic workload averages 20 deliveries per call and varies the transcript text. It includes compliant calls, revoked consent, missing identity, exact duplicates, intentional reordering, a sequence gap and credential solicitation. Every gap also supplies one event deliberately outside the reorder window. The harness checks exact SQLite run and event IDs, ordering, idempotency, expected rejections and deterministic alerts. Queue wait starts at submission. Detection time comes from the finding. Commit time spans the ingest operation that first made the alert available.

The runs used Windows 11 build 26300, Ryzen 5 5600H with 6 physical and 12 logical cores, 15.4 GiB usable RAM, Python 3.12.3 and uv 0.13.7. Achieved rates include starts, finalization and reconciliation. JSON outputs include dispatch and call arrival rates, CPU time and latency sample counts.

| Peak active | Calls | Offered → achieved events/s | Queue peak / waits | p95 queue / ingest ms | p95 detection / commit ms | p95 final ms | Peak RSS MiB |
| ---: | ---: | --- | --- | --- | --- | ---: | ---: |
| 1 | 8 | 23 → 23.1 | 1 / 0 | 0.15 / 4.45 | 2.097 / 3.12 | 14.77 | 126.2 |
| 8 | 32 | 231 → 222.8 | 8 / 0 | 1.85 / 6.29 | 2.558 / 3.33 | 73.20 | 129.1 |
| 16 | 48 | 231 → 220.1 | 16 / 0 | 4.80 / 7.55 | 2.851 / 3.58 | 66.08 | 130.3 |
| 32 | 64 | 450 → 380.7 | 16 / 303 | 29.67 / 12.90 | 2.350 / 6.85 | 74.30 | 132.1 |
| 64 | 128 | 450 → 382.8 | 16 / 970 | 31.99 / 12.50 | 2.780 / 8.24 | 64.44 | 137.1 |
| 128 | 128 | 450 → 346.6 | 16 / 642 | 31.68 / 12.54 | 2.764 / 5.97 | 67.71 | 139.6 |

All six runs drained the queue and matched their simulator verdicts. They had zero processing exceptions, ordering or persistence errors, deterministic misses and failure-path PASS results. There were 20 intentional active-capacity rejections and 51 expected reorder-window rejections. At the 450 events/s target, the queue reached its bound and p95 round drain was 33.57–39.91 ms. The observed scheduling lag and producer backpressure limit any steady-state inference from these tests. [1 active](../reports/performance/phase6-live-1.json) · [8 active](../reports/performance/phase6-live-8.json) · [16 active](../reports/performance/phase6-live-16.json) · [32 active](../reports/performance/phase6-live-32.json) · [64 active](../reports/performance/phase6-live-64.json) · [128 active](../reports/performance/phase6-live-128.json)

The like-for-like Phase 4 workload used one worker and 250 varied calls. This phase measured 457.2 events/s versus 485 events/s historically, a 5.7% decline on one run. Alert commit p95 was 2.51 ms versus 2.45 ms, and both runs had five semantic disposition mismatches. [Comparable run](../reports/performance/phase6-default-250-live-varied.json)

## Simulated provider concurrency

A separate call entered simulated inference before the measured waves. The simulator used two slots, deterministic delays around the observed smoke mean and one injected outage. Five local attempts were made. Forty measured calls returned 11 capacity-exhausted, 20 budget-exhausted, one outage, five incomplete-evidence and three evaluated statuses. The probe also completed. Four deterministic alerts persisted while simulated inference was in flight, with zero processing or persistence errors, deterministic misses and failure-path PASS results. The 25 mismatches against simulator label verdicts include deferrals under provider unavailability and the deliberately clean simulated outputs.

Peak active was nine including the probe. At a 450 events/s schedule the harness achieved 151.4 events/s while waves waited for hosted finalization. Commit p95 was 9.39 ms and finalization p95 was 1.283 s. Peak RSS was 129.6 MiB. External requests were zero. [Simulated-provider measurements](../reports/performance/phase6-live-mock.json)

## Commands

Run sequentially with fresh database and report paths each time.

```powershell
$matrix = @(@(8,1,23), @(32,8,231), @(48,16,231), @(64,32,450), @(128,64,450), @(128,128,450))
foreach ($row in $matrix) {
  $calls, $width, $rate = $row
  uv run --locked python -m voiceguard.concurrent_load --calls $calls --active $width --rate $rate --database "runtime/phase6-measured-$width.db" --output "reports/performance/phase6-live-$width.json"
}
uv run --locked python -m voiceguard.concurrent_load --calls 40 --active 8 --rate 450 --simulated --database runtime/phase6-measured-mock.db --output reports/performance/phase6-live-mock.json
uv run --locked voiceguard benchmark --calls 250 --mode live --prevalence 0.25 --transcript-mix varied --database runtime/phase6-default-live-comparable.db --output reports/performance/phase6-default-250-live-varied
```
