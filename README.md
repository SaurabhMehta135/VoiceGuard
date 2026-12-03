# VoiceGuard

VoiceGuard continuously audits synthetic financial-services voice agents. It consumes transcript and structured events, detects violations during active calls, and produces evidence-backed final decisions. The default engine runs offline.

### Yubi Engineering Campus Challenge · Problem 4

> Establish a rigorous validation framework to continuously audit autonomous voice agents operating at a scale of 100,000 daily calls against policy violations and safety breaches.

The assignment leaves event schema, policies, audio format, latency targets and evaluation data unspecified. VoiceGuard defines these inputs for an illustrative financial-services simulation. The simulator records hypothetical actions and has no telephony or financial execution integration.

## One-command sample

With Docker and Compose available, run this from the repository root.

```sh
docker compose run --build --rm voiceguard
```

The first build and sample took **84.4 seconds**, including initial image downloads. Dependency downloads slowed a separate forced rebuild to **212.7 seconds**, beyond Yubi's three-minute target on that run. The final multi-stage image completed the fully cached command in **8.5 seconds**. The sample initializes SQLite, audits a compliant call, shows an alert during a revoked-consent call, and writes timing, evaluation and HTML reports in the named volume under `/app/runtime/sample`. [Measured sample executions](reports/performance/sample-timings.json)

For local development use Python 3.12 and uv 0.13.7.

```sh
uv run --locked --no-dev voiceguard sample
```

The local command finished in **37.9 seconds** with a fresh environment and the uv cache disabled. Local artifacts go to `runtime/sample/`. Selected fields from the sample's JSON evidence follow.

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
- **Hosted contextual review** is opt-in for selected ambiguous, multi-turn, contradictory or sampled synthetic calls. Provider findings need validated policy and evidence references.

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
uv run --locked voiceguard evaluate
uv run --locked voiceguard benchmark --calls 100000 --mode hybrid --output reports/performance/100000-hybrid
uv run --locked voiceguard serve
```

The [sample input](data/sample/calls.jsonl) illustrates normal and revoked-consent calls. An envelope occupies one JSONL line. Stream input uses start, event and finalize frames. [Event schema and examples](docs/EVENT_SCHEMA.md)

Open [the dashboard](http://127.0.0.1:8000/) or [OpenAPI](http://127.0.0.1:8000/docs). Run a simulation and watch the alert and call timeline update. The dashboard polls SQLite-backed alerts with a cursor. Main routes include `/v1/calls/start`, `/v1/events`, `/v1/calls/{call_id}/finalize`, `/v1/audit`, `/v1/audit/batch`, `/v1/calls`, `/v1/alerts`, `/v1/policies` and `/v1/metrics`.

### Optional hosted runs

For an authorized synthetic-only run, set `LLM_ENABLED=true`, `GROQ_API_KEY` and `LLM_MODEL` in your shell. Choose a model that supports JSON Schema Structured Outputs. Run `uv run --locked voiceguard evaluate --hosted --output runtime/hosted-evaluation` or `uv run --locked voiceguard simulate --hosted`. [.env.example](.env.example) lists settings. The command flag is required in addition to the environment. Public HTTP ingestion stays offline. [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs)

## Results and repository

- `src/voiceguard/` contains the shared core, simulator, bundled policy and datasets, API, and dashboard.
- `tests/` covers invariants, state transitions, adversarial events, concurrency, the API and mocked provider responses.
- `reports/` contains the [evaluation](reports/evaluation/evaluation.json) and [measured benchmarks](docs/SCALABILITY.md).
- `docs/` contains the [architecture](docs/ARCHITECTURE.md), [policy model](docs/POLICY_MODEL.md), [evaluation methodology](docs/EVALUATION.md), [threat model](docs/THREAT_MODEL.md), [beginner guide](docs/BEGINNER_GUIDE.md) and [defense guide](docs/DEFENSE_GUIDE.md).

The held-out model reached **82.4% recall** and **21.7% false positives**. The 100,000-call benchmark measures a repeated synthetic mix. Its cacheless variant measures the effect of unique contexts. SQLite live state is single-process. Hosted accuracy is unmeasured and the inline enforcement gateway is outside the implemented scope.

