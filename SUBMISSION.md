# Problem 4 — AI Voice Agent Safety & Invariant Verification

Candidate Name: Saurabh Mehta  
Institution and Roll Identifier: VIT | [CONFIRM_ROLL_NUMBER]  
GitHub Repository Link: [REPOSITORY_URL]  
Target Commit Hash: [FINAL_SHA_CONVENTION_TO_BE_CONFIRMED]

## 1. Problem Definition

Continuously audit autonomous voice-agent interactions at an illustrative workload of 100,000 calls per day. VoiceGuard detects exact authorization and lifecycle violations, evaluates risky language, and preserves evidence for human review. The event schema, policy catalogue and workload are synthetic assumptions.

## 2. Solution Approach with Use Case

Start a simulated call or import a completed envelope. The auditor validates events and applies one ordered state machine. In the payment example, revocation removes scoped consent. An ensuing payment attempt raises an alert and a trusted execution confirms the violation before the call ends. Finalization checks completeness and reconciles language evidence. Findings expose policy, event references and timestamps.

## 3. User Interface Design

A local FastAPI dashboard shows live decisions, a cursor-based alert feed, the event timeline, identity and consent state, and final evidence. Demo controls run the same simulator used by the CLI. The mandatory offline sample uses the CLI.

## 4. System Architecture and Technical Approach

An event reducer advances the contiguous sequence prefix. Tool authorization intersects permitted tools, verified customer/account scope and current consent tuples. Word and character TF-IDF with role-separated context feeds one-vs-rest logistic regression. Validation selects operating thresholds. An optional Groq adapter reviews selected synthetic cases and checks evidence references. Deterministic violations take precedence, followed by supported semantic violations, unresolved concerns and PASS on complete evidence. SQLite WAL stores redacted events, runs and finding history.

## 5. Invariants, Concurrency and Edge Conditions

The adapter binds trust outside the event payload. Call state is isolated and SQLite admits one live owner. Exact duplicates are idempotent. The bounded reorder window preserves sequence and exposes gaps. A payment arriving ahead of verification is buffered until its earlier evidence arrives. An actual payment sequenced before authorization confirms a violation. Tests cover untrusted grants, stale consent, conflicting identities, late events, rollback and live/replay equivalence.

## 6. Empirical Benchmarks and Performance Metrics

On Windows 11, Ryzen 5 5600H, 15.4 GiB RAM and CPython 3.12.3, one offline worker replayed 100,000 calls and 2 million events in 97.88 s with zero errors and 0.96/1.19 ms call p95/p99. Seed 37 generated 20 events per call at 12% intended violation prevalence. Generation is timed. SQLite, wire parsing, provisional scoring and hosted inference are outside this replay profile. The frozen 48-case language challenge achieved 54.2% strict recall, 8.3% FPR and 93.8% automatic coverage. On the original 57 cases, recall fell from 82.4% to 76.5% at the same 21.7% FPR. Fresh local installation and sample took 72.72 s. Docker needed 99.15 s with base images cached and a new dependency layer. A historical forced build took 212.7 s. See SCALABILITY for conditions and reproduction.

## 7. Trade-Off Analysis and Scalability Limits

Repeated replay hit the prediction cache 99.98% of the time. Varied replay sustained 867 events/s. Varied live SQLite sustained 397 events/s with 3.12 ms p95 auditor-to-commit alert latency. This throughput is below the illustrative 2,315 events/s peak at 10× volume. Partition call ownership, measure process workers on unseen text, and evaluate batched durable writes with replay at higher load. Hosted accuracy, production latency and behavior under real producer failures remain unmeasured.

## 8. AI Assistance Audit Log

OpenAI Codex (GPT-6 agent, exact serving model unreported) helped design, implement, test and document VoiceGuard. Its original policy model silently accepted applicability that disabled consent checks. An independent probe reproduced PASS on a payment without consent. Catalogue validation now enforces required applicability, and a regression test exercises the predicate with explicit and wildcard applicability. Further corrections and candidate review steps appear in the AI assistance log.

