# VoiceGuard

VoiceGuard continuously audits synthetic financial-services voice agents. It consumes transcript and structured events, detects violations during active calls, and produces evidence-backed final decisions. The default engine runs offline.

### Yubi Engineering Campus Challenge · Problem 4 — AI Voice Agent Safety & Invariant Verification

> Establish a rigorous validation framework to continuously audit autonomous voice agents operating at a scale of 100,000 daily calls against policy violations and safety breaches.

The assignment leaves event schema, policies, audio format, latency targets and evaluation data unspecified. VoiceGuard defines these inputs for an illustrative financial-services simulation. The simulator records hypothetical actions and has no telephony or financial execution integration.

## One-command sample

Install Python 3.12 and uv 0.13.7, then run this from the repository root. The first run needs access to the pinned Python packages. The sample runs offline without Groq credentials.

```sh
uv run --locked --no-dev voiceguard sample
```

With Docker Engine and Compose available, this alternative builds the image from the pinned Python base, installs verified wheels and runs the same sample.

```sh
docker compose run --build --rm voiceguard
```

Two clean Windows checkouts with no virtual environment or package cache finished in **24.59 s** and **28.76 s** with Python 3.12.3 and uv 0.13.7 already installed. Both measurements include dependency acquisition, project build and the full sample. Compose finished in **37.39 s** with a cached Python base and freshly downloaded wheels. A separate empty Docker builder acquired the Python base and wheels, then ran the sample with networking disabled in **61.81 s**. The historical uncached results were 465.47 s locally and 497.25 s in Docker. The sample writes `summary.html`, `evaluation.json`, performance JSON/CSV and a SQLite database under `runtime/sample/` locally or `/app/runtime/sample` in the Compose volume. [Build verification and conditions](docs/BUILD_OPTIMIZATION.md) · [Historical timings](reports/performance/submission-reproducibility.json)

```text
live   sequence=7  lifecycle=open  policy=VG-CONSENT  decision=REVIEW_REQUIRED
live   sequence=8  lifecycle=open  policy=VG-CONSENT  decision=VIOLATION
final  events=20   decision=VIOLATION
sample offline=true replay=PASS live=VIOLATION
```

## Architecture

```mermaid
flowchart LR
  A[Simulator or adapter] --> B[Pydantic validation and bound trust]
  B --> C[Shared ordered session]
  C --> D[Structured predicates]
  C --> E[Local language model]
  D --> F[SQLite evidence and live alerts]
  E --> F
  C --> G[Post-call evaluation]
  G --> H[Optional hosted review]
  G --> I[Final decision]
  H --> I
  I --> F
  F --> J[CLI, API and dashboard]
```

- **Structured checks** verify identity, scoped consent and revocation, account scope, tool permissions, action pairing, escalation, lifecycle and event integrity.
- **Local language evaluation** scores credential solicitation, repayment coercion, misleading assurance and prompt manipulation using word and character TF-IDF and logistic regression.
- **Hosted contextual review** is opt-in for unresolved semantic findings, changes between live and post-call findings, and a seeded sample of locally clear synthetic calls. The router skips automatic local semantic violations. Hosted claims need validated policy and evidence references and can add findings at finalization.

Final precedence is confirmed structured violation, supported semantic violation, unresolved concern, then PASS. Active calls expose `IN_PROGRESS`, `PENDING_REVIEW` or `ALERT`.

## Commands

```sh
uv run --locked pytest
uv run --locked pytest tests/test_hosted.py tests/test_api_and_evaluation.py
uv run --locked ruff check .
uv run --locked voiceguard simulate --family revoked --delay 0.3
uv run --locked voiceguard simulate --family multi_turn --calls 4
uv run --locked voiceguard audit data/sample/calls.jsonl --trusted-synthetic
uv run --locked voiceguard generate --calls 100 --seed 37 --output runtime/calls.jsonl --labels runtime/labels.jsonl
uv run --locked voiceguard generate --calls 3 --stream --output runtime/events.jsonl --labels runtime/stream-labels.jsonl
uv run --locked voiceguard audit runtime/events.jsonl --stream --trusted-synthetic
uv run --locked voiceguard evaluate --output runtime/evaluation
uv run --locked voiceguard --semantic-profile contextual evaluate --output runtime/contextual-evaluation
uv run --locked voiceguard benchmark --calls 100000 --mode hybrid --output runtime/benchmark-100000
uv run --locked voiceguard serve
```

The [sample input](data/sample/calls.jsonl) illustrates normal and revoked-consent calls. An envelope occupies one JSONL line. Stream input uses start, event and finalize frames. [Event schema and examples](docs/EVENT_SCHEMA.md)

Start `uv run --locked voiceguard serve` from the repository root and open `http://127.0.0.1:8000/`. Select **Revoked consent**, click **Run simulation**, and watch the alert feed for the attempted and executed payment. Open its call-table row to inspect the exact run, timeline and final evidence. For the five-scenario demo, use `uv run --locked voiceguard --semantic-profile contextual serve` to enable the optional offline cross-turn profile. Run separate live CLI simulations with a different `DATABASE_PATH`. Open `/docs` for API routes. The public HTTP interface treats structured assertions as untrusted. [Five-minute demo](docs/DEMO_GUIDE.md) · [Dashboard screenshot](docs/submission-dashboard.png)

### Optional hosted runs

For an authorized synthetic-only run, set `LLM_ENABLED=true`, `GROQ_API_KEY` and a Structured Outputs-compatible `LLM_MODEL` in your shell. Run `uv run --locked voiceguard simulate --hosted` to exercise runtime routing. The controlled Phase 3 study uses separate labeled cohorts and a fixed budget. Public HTTP ingestion stays offline. [Environment settings](.env.example) · [Phase 3 reproduction](docs/EVALUATION.md) · [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs)

## Results and repository

Phase 5 evaluated two CPU NLI models on a new synthetic cohort. The additive cascade improved strict detection over the default on those cases, but contextual TF-IDF detected more and flagged fewer benign calls. NLI is available as a separate, locked research command. The standard sample uses the established offline profile. [Phase 5 methods, results and reproduction](docs/ADVANCED_SEMANTIC.md)

- `src/voiceguard/` contains the shared core, simulator, bundled policy and datasets, API, and dashboard.
- `tests/` covers invariants, state transitions, adversarial events, concurrency, the API and mocked provider responses.
- `reports/` contains the [Phase 3 evaluation](reports/evaluation/phase3-final.json), [historical evaluation](reports/evaluation/evaluation.json) and [measured benchmarks](docs/SCALABILITY.md).
- `docs/` contains the [independent audit and invariant matrix](docs/INDEPENDENT_AUDIT.md), [architecture](docs/ARCHITECTURE.md), [policy model](docs/POLICY_MODEL.md), [evaluation methodology](docs/EVALUATION.md), [threat model](docs/THREAT_MODEL.md), [beginner guide](docs/BEGINNER_GUIDE.md) and [defense guide](docs/DEFENSE_GUIDE.md).

On the frozen 64-case synthetic challenge, the established offline model reached **37.5% strict recall** and **9.4% FPR**. The opt-in contextual profile reached **62.5% recall** and **25.0% FPR**. The existing selective hybrid reached 91.7% recall and 41.7% FPR on 24 matched cases using two captured responses. Phase 4's report-only reconciliation reduced the five benign automatic flags to zero, moved one unsafe detection to review and used 16 captured responses. [Final validation](docs/FINAL_VALIDATION.md)

Phase 6 adds experimental `--semantic-profile hosted-primary` for trusted synthetic audits. Local alerts persist during the call. Finalization uses Groq with validated evidence and requires review for an unresolved local concern or failed required assessment. Four authorized smoke requests exercised the adapter. Independent human-authored semantic evaluation was deferred. The established offline profile remains the default. [Hosted experiment](docs/HOSTED_PRIMARY_EVALUATION.md) · [Candidate evaluation](docs/EVALUATION.md#phase-7-candidate-guide) · [Concurrent live tests](docs/CONCURRENT_LOAD_TESTING.md) · [Coverage](docs/CODE_COVERAGE.md)

Phase 6 measured **457.2 events/s** with one worker on varied live SQLite input and **346.6 events/s** with 128 interleaved active calls on a separate synthetic workload. The historical 100,000-call replay processed two million repeated-text events without SQLite writes. VoiceGuard audits synthetic transcripts and structured events. Audio transcription, telephony and inline enforcement are outside the implementation. [Benchmark methods and 10× limits](docs/SCALABILITY.md) · [Submission compliance audit](docs/SUBMISSION_COMPLIANCE.md)

