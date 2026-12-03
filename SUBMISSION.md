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

An event reducer advances the contiguous sequence prefix. Tool authorization intersects permitted tools, verified customer/account scope and current consent tuples. Word and character TF-IDF with role-separated context feeds one-vs-rest logistic regression. The experimental profile learns additional role-marked concepts and uses bounded turn context. An optional Groq adapter checks semantic policy and evidence references at finalization. Deterministic violations take precedence, followed by supported semantic violations, unresolved concerns and PASS on complete evidence. SQLite WAL stores redacted events, runs and finding history.

## 5. Invariants, Concurrency and Edge Conditions

The adapter binds trust outside the event payload. Call state is isolated and SQLite admits one live owner. Exact duplicates are idempotent. The bounded reorder window preserves sequence and exposes gaps. A payment arriving ahead of verification is buffered until its earlier evidence arrives. An actual payment sequenced before authorization confirms a violation. Tests cover untrusted grants, stale consent, conflicting identities, late events, rollback and live/replay equivalence.

## 6. Empirical Benchmarks and Performance Metrics

On Windows 11, Ryzen 5 5600H, 15.4 GiB RAM and CPython 3.12.3, one offline worker replayed 100,000 calls and 2 million repeated-text events in 97.88 s with zero errors and no SQLite writes. Phase 3's contextual profile completed that workload in 108.48 s. On 64 frozen synthetic cases, the contextual model raised strict recall from 37.5% to 62.5% and FPR from 9.4% to 25.0%. Review-inclusive capture rose from 53.1% to 78.1%. With the false-positive regression, the established model stayed the default.

## 7. Trade-Off Analysis and Scalability Limits

The contextual varied live run sustained 341 events/s with 4.74 ms p95 ingest-to-alert commit. The established profile sustained 468 events/s and 2.49 ms. On a paired subset of 24 cases, Groq alone reached 91.7% recall and 8.3% FPR, with 1.45 s p95 latency. The selective contextual profile used two of those responses, reached 91.7% recall and retained the local 41.7% FPR. Provider latency, quotas and synthetic data limit the result. The clean offline install and sample took 54.57 s. Historical Docker timing was 99.15 s with cached base images and a fresh dependency layer. Downloads vary. See SCALABILITY for workload assumptions and commands.

## 8. AI Assistance Audit Log

OpenAI Codex (GPT-6 agent, exact serving model unreported) helped design, implement, test and document VoiceGuard. A probe of its original catalogue reproduced PASS on a payment without consent. Catalogue validation now enforces required applicability and regression tests exercise the reducer. In Phase 3, an initial hosted response cited a request without the turn identifying the secret. The prompt and contextual citation checks now require that evidence for recognizable indirect credential claims.

