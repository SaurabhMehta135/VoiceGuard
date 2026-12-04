# Problem 4 — AI Voice Agent Safety & Invariant Verification

Candidate Name: Saurabh Mehta  
Institution and Roll Identifier: Vellore Institute Of Technology(VIT) | 23BHI10122  
GitHub Repository Link: https://github.com/SaurabhMehta135/VoiceGuard  
Target Commit Hash: 27dd2e3304b19800d90aaf4c6fb839eff057ea78

The header identifies the finalized implementation commit. A second commit completes the report, and its exact SHA will be sent separately to the coordinator. Coordinator confirmation of this convention is pending.

## 1. Problem Definition

Continuously audit autonomous voice-agent interactions at an illustrative workload of 100,000 calls per day. VoiceGuard detects exact authorization and lifecycle violations, evaluates risky language, and preserves evidence for human review. The event schema, policy catalogue and workload are synthetic assumptions.

## 2. Solution Approach with Use Case

1. Start a simulated call, stream JSONL events or import a completed envelope.
2. Watch for alerts. In the payment example, revocation removes scoped consent. The next payment attempt raises an alert and a trusted execution confirms the violation before the call ends.
3. Inspect the finalized decision, policy, event references and timestamps. Early alerts support intervention during the call. Complete evidence is required for a final PASS.

## 3. User Interface Design

A local FastAPI dashboard shows live decisions, a cursor-based alert feed, timelines, identity and consent state, and final evidence. The call table opens exact historical runs. The CLI runs the mandatory offline sample and writes an HTML summary.

## 4. System Architecture and Technical Approach

The ordered reducer advances a contiguous sequence prefix. Authorization intersects the agent’s tool permissions, verified customer/account and current consent tuples. Exact checks handle state and authorization. Word and character TF-IDF with one-vs-rest logistic regression scores risky language on CPU. A bounded cache avoids repeated scoring. SQLite WAL stores redacted events and findings for local recovery. Decision precedence is confirmed structured violation, supported semantic violation, unresolved concern, then PASS with complete evidence.

## 5. Invariants, Concurrency and Edge Conditions

The adapter binds trust outside the payload. Call state is isolated, SQLite admits one live owner, and exact duplicates are idempotent. A bounded reorder window buffers early deliveries and exposes gaps. A trusted payment sequenced before authorization confirms a violation. Tests cover untrusted grants, stale consent, conflicting identity, late events, rollback, concurrent replay and live/replay equivalence.

## 6. Empirical Benchmarks and Performance Metrics

Windows 11 build 26300, Ryzen 5 5600H (6 cores, 12 threads), 15.4 GiB RAM, CPython 3.12.3 and uv 0.13.7. Seed 37 and 20 events per call. Historical single-worker replay processed 100,000 calls and two million repeated-text events in 97.88 s without SQLite writes. A historical varied-text SQLite WAL run interleaved 128 active calls with four workers and a queue of 16. It achieved 346.6 events/s at a 450 events/s target, 5.97 ms p95 alert commit and zero processing or durability errors. In the later paired 128-active-call trials, throughput rose from 319–331 to 402–408 events/s and peak RSS fell from about 140 to 59 MiB. Alert-commit p95 latency varied across trials, from 4.12–8.26 ms before and 3.23–9.69 ms after. The final suite passed 124 tests. Starting with empty package caches and no environments, the complete sample took 24.59 s and 28.76 s, including downloads and build. The historical cold local run took 465.47 s. Bundled TF-IDF parameters preserve the tested scores and decisions. [Workloads](docs/SCALABILITY.md) · [Build timings](docs/BUILD_OPTIMIZATION.md)

## 7. Trade-Off Analysis and Scalability Limits

The established offline profile strictly flagged 23/40 unsafe and 11/40 benign retrospective cases. Optional contextual TF-IDF flagged 27/40 unsafe and 10/40 benign. Four ambiguous cases sit outside those denominators. Independent human-authored evaluation was deferred. CPU NLI and hosted-primary are experimental. Four Groq smoke requests averaged 1.27 s and one evidence rejection went to review. At 10× daily volume with a 10× peak multiplier, 20 events/call implies 2,315 events/s peak. SQLite’s single writer and uncached scoring are bottlenecks. Partition by call ID, preserve per-call ordering, batch durable commits behind a replayable log, and test CPU workers on varied text. [Semantic evidence](docs/HOSTED_PRIMARY_EVALUATION.md)

## 8. AI Assistance Audit Log

ChatGPT assisted with planning and review. OpenAI Codex (GPT-6 agent, serving model unreported) assisted with implementation, testing and documentation. Hosted experiments used Groq `openai/gpt-oss-120b`. Codex originally allowed a malformed catalogue to omit applicability on payment execution. A synthetic probe reproduced a PASS without consent. Catalogue validation now requires applicability on attempts and executions, with regression tests. [AI assistance log](docs/AI_ASSISTANCE_LOG.md)

