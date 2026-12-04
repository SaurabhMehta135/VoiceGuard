# Build and run verification

The original four-page *Yubi Engineering Campus Challenge: Guidelines & Protocol* (local PDF SHA-256 `7d96cb768d37494f426bca90899476add0c318b155c93fad4fd783b0722d4ce8`) says on page 2, technical mandate 1, “Include a single execution command in README.md (e.g., `make run` or `docker run`) that builds and runs the solution end-to-end on sample evaluation data within 3 minutes.” All first-run timings below include project setup or image build, any dependency work, the actual offline sample, SQLite and report generation. Python 3.12 and uv 0.13.7 are the local prerequisites. Docker Engine and Compose are the container prerequisites. The target is under 180 s, with an engineering target of under 120 s.

```sh
uv run --locked --no-dev voiceguard sample
```

## Cause of the over-limit runs

Historical cold Windows and Docker runs took **465.47 s** and **497.25 s**. Their cached release rechecks took **20.69 s** and **17.65 s**. The slower Docker run had pinned base images cached and spent **472.4 s** in dependency installation setup. BuildKit timestamps place **471.4 s** before all packages were prepared, about **0.85 s** in installation, **0.001 s** in locked resolution and **0.2 s** in context transfer. The complete image build took 486.24 s, including export and layer preparation. The sample's engine took 6.27 s. No dependency source compilation appeared. Python and uv were already available in the pinned images. Windows used existing Python and uv and logged eight transient rename retries. Its final package installation took 1.03 s. The historical Windows and Docker wheel acquisitions overlapped. [Historical timing record](../reports/performance/submission-reproducibility.json)

Package sizes are compressed compatible wheels from the lock. Times below are per-wheel windows from logged `Downloading` to `Downloaded` and include any uv extraction during acquisition. The windows overlap. There is no independent byte-throughput or extraction trace for the historical runs.

| Wheel | Windows bytes | Linux bytes | Historical Docker window | Isolated Windows diagnostic window |
| --- | ---: | ---: | ---: | ---: |
| SciPy 1.18.1 | 36,658,278 | 35,344,199 | 470.48 s | 261.11 s |
| NumPy 2.2.6 | 12,614,190 | 16,527,618 | 316.89 s | 154.19 s |
| scikit-learn 1.6.1 | 11,110,613 | 13,147,700 | 254.99 s | 145.86 s |
| pydantic-core 2.33.2 | 1,955,866 | 2,002,028 | 50.01 s | 38.79 s |
| cloudpickle 3.1.3, joblib 1.6.0 and threadpoolctl 3.8.0 | 360,605 | 360,605 | Grouped with other small packages | Grouped with other small packages |

The isolated Windows diagnostic prepared the old dependency set with a new uv cache. SciPy finished at 262.09 s and the 23 packages installed in 0.47 s. The editable project build completed after roughly 13 s and overlapped downloads. The diagnosis uses the install portion because the editable source was updated before this diagnostic's sample started. No historical full-run timing was replaced. Wheel acquisition dominated on both platforms. The logs establish slow effective transfer and overlapping downloads. They cannot attribute the slowdown to the ISP, network path, endpoint or any specific retry behavior. Cache reuse, wheel-only installation, project-build avoidance and a small Docker context were already present in the original container build.

## Changes and dependency isolation

The mandatory path loads the established TF-IDF and one-vs-rest logistic-regression parameters from three versioned JSON files. The previous application fitted the same classifier on every startup. The exporter reconstitutes that existing deterministic fit using the pinned stack, corpus and options and serializes its vocabulary, IDF, coefficients and intercepts. The runtime applies the same ordered word/character/context/cue feature blocks, sublinear TF, per-block L2 normalization, block weights, and sigmoid. It keeps the original redaction, context selection, policy thresholds, model IDs and evidence routing. It validates the parameter schema and training profile before inference. Parameters operate on arbitrary new text. [Runtime](../src/voiceguard/semantic_inference.py) · [Exporter](../src/voiceguard/semantic_training.py)

| Use | Dependencies |
| --- | --- |
| Audit, schema validation and persistence | Pydantic and pydantic-core, with Python's SQLite and standard-library inference |
| API and dashboard | FastAPI, Starlette, AnyIO and Uvicorn with their locked transitive wheels |
| Hosted review and hosted-primary | HTTPX and its locked HTTP, encoding and certificate dependencies. Provider use remains explicitly enabled. |
| Benchmark in the mandatory sample | psutil for system and memory counters. Standard-library inclusive quantiles preserve linear interpolation. |
| Reference training and parity | Exact NumPy and scikit-learn pins in the `training` group, including locked SciPy, joblib, cloudpickle and threadpoolctl. `dev` includes `training` for regression tests. |
| Optional CPU NLI | Separate lock with NumPy, ONNX Runtime and Tokenizers. Model assets are prepared separately. |
| Development and packaging | pytest, pytest-cov, Hypothesis and Ruff in `dev`. Hatchling and its transitive constraints are used to build the local distribution. |

The Windows runtime wheel payload decreased from **64,340,719** to **3,597,033 bytes** and Linux amd64 decreased from **69,056,418** to **3,676,296 bytes**, about 94% and 95% respectively. The fresh Windows project build also acquires 314,485 bytes of pinned Hatchling and supporting wheels, based on the PyPI artifact records. The runtime install contains 16 third-party wheels. PyTorch, Transformers, CUDA, optional NLI packages and weights, development tools, and the scientific training stack are absent from the runtime install.

Docker's intermediate inference-only design still needed a **19.34 MB** uv image layer from GHCR. A new isolated builder took **213.54 s** including BuildKit bootstrap and the cold base pulls. This exposed a second cold-start cost. The retained Dockerfile uses pip from the exact pinned Python base and a generated `--require-hashes` export of the runtime lock. It uses wheels only, validates the installed dependency graph and avoids acquiring a separate installer image. A regression test compares the export byte-for-byte with current uv output. The Docker build still isolates the dependency layer and caches package downloads. The local `uv run` command and root lock remain the local source of truth. [uv lock export](https://docs.astral.sh/uv/concepts/projects/export/) · [pip hash-checking](https://pip.pypa.io/en/stable/topics/secure-installs/) · [Docker cache behavior](https://docs.docker.com/build/cache/invalidation/)

```sh
uv export --offline --locked --no-dev --no-emit-project --no-header --no-annotate --output-file requirements-runtime.txt
uv run --locked --no-dev --group training python -m voiceguard.semantic_training --output runtime/parameter-export
```

The training command produces reviewable files separately from the bundled parameters. Intentional training-data changes require regenerating and reviewing the artifacts. Historical Phase 4, 5 final and Phase 6 reports remain tied to their original frozen revisions. The current exploratory Phase 5 `evaluate` command runs with the installed, locked runtime and locally prepared NLI assets.

## Artifact choices

The three UTF-8 JSON files add **2,819,338 bytes** of reviewable parameters. They contain project-trained weights derived from bundled synthetic examples. No third-party model checkpoint, executable wheel, wheelhouse, or prebuilt application image is distributed. Platform-specific wheel bundles were considered. A Windows and Linux wheelhouse would need a complete, hash-verified CPython 3.12 wheel set for each architecture, a per-wheel redistribution and notice review, and measured checkout/acquisition costs. The delivered lock includes package names, exact versions, URLs, sizes and SHA-256 values for the supported wheels. Fresh installs from the official package index meet the timing gate, so no wheelhouse or registry handoff is required for the demonstrated path. An installed-wheel offline check confirms the distribution contents. The Docker sample also runs with network access disabled.

## Verification boundaries

The benchmark record identifies the source snapshots, environment, commands, cache starting state and sample outputs. Measurements use Windows 11 Home build 26300, a Ryzen 5 5600H with six cores and 12 threads, 15.4 GiB available memory, Python 3.12.3 and uv 0.13.7. Docker Desktop 4.101.0 runs Engine 29.10.1 and Compose 5.8.1 on Linux amd64 with 12 CPUs and about 7.46 GiB of VM memory. Docker uses Python 3.12.12. The host used Wi-Fi with an observed 72.2 Mbps negotiated link. That value describes the local Wi-Fi link. Effective registry transfer varied. Platform tool installation, repository checkout and organizer infrastructure remain outside these local start conditions. [Commands and measurements](../reports/performance/build-optimization.json)

| Configuration | Setup or build through image | Sample engine | Complete wall time |
| --- | ---: | ---: | ---: |
| A. Windows, existing environment and warm cache | Environment reused | 10.64 s | 11.94 s |
| B. Windows, fresh environment and warm cache | 0.16 s through installation | 8.00 s | 9.66 s |
| C. Windows, clean source, no environment and empty cache | 17.15 s through installation | 6.00 s | **24.59 s** |
| C repeat. Same conditions and a second empty cache | 17.24 s through installation | 10.03 s | **28.76 s** |
| D. Docker forced rebuild with cached Python base and an existing pip cache mount | 26.01 s | 5.55 s | 32.99 s |
| E. Docker Compose with cached Python base, new pip cache and fresh layers | 29.74 s | 6.17 s | **37.39 s** |
| Docker Compose, cached layers | 1.09 s | 5.50 s | 7.80 s |
| F. Offline install from bundled wheels | Wheelhouse deferred | — | — |
| G. New isolated Linux amd64 Docker builder pulls the pinned Python base and wheels | 54.86 s | 5.73 s | **61.81 s** |

All timed sample runs exited 0. D had a warm cache mount available, but pip downloaded all 16 wheels again. G includes builder registration and startup, a fresh pull of roughly 45.43 MB of Python layers, installation of 3.68 MB of locked wheels, and the application build. The Docker host already had the BuildKit driver image. The earlier intermediate G result included acquisition of that driver image (38.6 s) and the separate uv image layer (134.7 s). The final G used `docker run --rm --network none` after the build and includes that command's wall time. The standard Compose command was independently verified in E and with warm layers. [Exact commands, hashes and timings](../reports/performance/build-optimization.json)

On Windows the C repeat spent 8.27 s in the editable build and backend setup, which overlapped the wheel fetches. pydantic-core was the last visible wheel at 17.17 s from command start. uv installed the 17 packages in 65 ms. In G the pinned Python layer download and extraction took 15.3 s, metadata lookup 3.7 s and dependency preparation and installation 26.8 s. Pip spent about 1.07 s installing after acquisition and then checked the resulting environment. Dependency source compilation was absent. The logs group package metadata, network transfer and extraction during preparation, so those components lack independent timings. A separate instrumented local run spent 24.4 ms on two model initializations, 6.8 ms opening SQLite, 5.82 s evaluating and producing its report, and 0.22 s on the benchmark including its outputs. Four timed `Path.write_text` calls totaled 2.3 ms and overlap the other timings. Python imports and startup are included in complete wall time and measured outside the sample engine counter.

The default offline sample continued to replay PASS, show VG-CONSENT review at sequence 7 and VIOLATION at sequence 8 during the open call, and finalize the 20-event live run as VIOLATION. Its 120-call benchmark, evaluation, HTML, SQLite and performance JSON/CSV all ran. Independent semantic quality evaluation remains deferred. The portability check ran on Windows and Linux amd64 against the evaluator copied before the optimization. It used existing training and evaluation rows, all historical Phase 3 and Phase 5 challenge conversations, 228 varied simulator conversations, and empty, novel, Unicode and normalization probes. Each platform compared **56,176** raw scores, **112,352** threshold comparisons, **12,906** evidence-reference sets and **1,368** complete audits across three profiles. All tested decision, finding and evidence projections matched. The largest raw error was `7.78e-16`, below the `2e-14` tolerance. Tests exercise custom cutoffs on both sides of real scores and custom policy ordering. Scores from different floating-point implementations may differ in their last bits, especially relevant if a custom cutoff is set within that tolerance of a raw score.

The mandatory suite passed 124 tests, including the original 115 and nine new regression cases. The existing Starlette/AnyIO warning and the optional real-NLI skip remained. A separate DeBERTa model smoke and one-case NLI evaluation passed using previously prepared local assets. The Chrome dashboard reproduced the five scenario outcomes, exact historical-run lookup and the pre-end alerts. Two novel synthetic envelopes produced PASS and VIOLATION when imported with bound trust, and REVIEW_REQUIRED for both when sent to the public HTTP adapter. Both locks, Docker configuration, Ruff lint and formatting, JavaScript syntax and SQLite integrity passed. The project built as wheel and sdist in 5.52 s. The wheel ran outside the checkout after an offline install using a fresh environment and cached locked wheels. The source and archives passed the credential and restricted-file scan.

Two alternating before/after 128-call live comparisons processed the same 2,560 scheduled events per trial. Throughput went from 319–331 to 402–408 events/s. Alert commit p95 ranged from 4.12–8.26 ms before and 3.23–9.69 ms after. Peak RSS decreased from roughly 140 to 59 MiB. All trials reported zero processing errors, ordering or persistence errors, and deterministic misses. These runs shared the host with the build verification, and the higher p95 in one trial shows the observed latency variation. [Live trial results](../reports/performance/build-optimization.json)

Raw execution inputs grew by about 2.82 MB. The prospective repository file set including documentation and reports grew from about 2.7 to 5.6 MB before Git compression. On the benchmark snapshot, the wheel grew from 109,377 to 877,767 bytes and the sdist from 460,196 to 1,216,295 bytes. The local Docker image shrank from 490,171,612 to 217,024,016 bytes. The exported parameter files were reproduced byte-for-byte on the measured machine. [Artifact hashes and sizes](../reports/performance/build-optimization.json)
