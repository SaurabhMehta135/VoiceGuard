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

An event reducer advances the contiguous sequence prefix. Tool authorization intersects permitted tools, verified customer/account scope and current consent tuples. Word and character TF-IDF features feed one-vs-rest logistic regression. Validation selects thresholds. An optional Groq adapter reviews selected synthetic cases and validates cited events. Deterministic violations take precedence, followed by supported semantic violations, unresolved concerns and PASS. SQLite WAL stores redacted events, runs and finding history.

## 5. Invariants, Concurrency and Edge Conditions

The adapter binds trust outside the event payload. Call state is isolated and each call has one writer. Exact duplicates are idempotent. The bounded reorder window preserves sequence and exposes gaps. Untrusted grants, stale consent, unauthorized execution, conflicting IDs and fabricated citations are tested. A failed storage write leaves the last committed snapshot, and insufficient evidence yields review. Bounded workers exert backpressure across calls.

## 6. Empirical Benchmarks and Performance Metrics

On Windows 11, AMD Ryzen 5 5600H, 15.4 GiB RAM and CPython 3.12.3, an offline single-worker hybrid run processed 100,000 synthetic calls and 2,000,000 events in 98.60 s with zero processing errors and 1.13/1.35 ms p95/p99. Seed 37 used 20 events per call and 12% intended violation prevalence. Timing includes generation and excludes SQLite writes, model initialization and hosted inference. The held-out local baseline reached 82.4% recall and 21.7% FPR (57 utterances). Fresh local installation and sample took 37.9 s. Docker's first build took 84.4 s through completion, with a later forced rebuild taking 212.7 s due to download speed. Reproduction commands and comparisons are in README and SCALABILITY.

## 7. Trade-Off Analysis and Scalability Limits

Four structured workers were 15% slower than one on this CPU-bound workload. SQLite commit overhead reduced hybrid replay throughput from 1,021 to 383 calls/s for the 10,000-call comparison. The cacheless model managed 1,438 events/s, below an illustrative 2,315 events/s peak at 10× volume. Partition call ownership, benchmark process workers on unseen text, and batch durable writes with replay. Hosted accuracy and production latency remain unmeasured.

## 8. AI Assistance Audit Log

OpenAI Codex (GPT-6 agent, exact serving model unreported) helped design, implement, test and document VoiceGuard. It initially typed event applicability as an identifier list despite the integrity policy using a wildcard. Test collection exposed the broken catalogue. Codex changed the field to accept event enums and an explicit wildcard, with a regression test. Further corrections and human review steps are in the AI assistance log.

