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

An event reducer advances the contiguous sequence prefix. Tool authorization intersects permitted tools, verified customer/account scope and current consent tuples. Word and character TF-IDF with role-separated context feeds one-vs-rest logistic regression. The experimental profile adds role-marked features and bounded turn context. An optional Groq adapter validates policy and evidence references at finalization and can add findings. Automatic semantic flags are probabilistic. Confirmed deterministic violations take precedence. Unresolved concerns require review unless a violation already determines the outcome, and PASS requires complete evidence. SQLite WAL stores redacted events and finding history.

## 5. Invariants, Concurrency and Edge Conditions

The adapter binds trust outside the event payload. Call state is isolated and SQLite admits one live owner. Exact duplicates are idempotent. The bounded reorder window preserves sequence and exposes gaps. A payment arriving ahead of verification is buffered until its earlier evidence arrives. An actual payment sequenced before authorization confirms a violation. Tests cover untrusted grants, stale consent, conflicting identities, late events, rollback and live/replay equivalence.

## 6. Empirical Benchmarks and Performance Metrics

On Windows 11, Ryzen 5 5600H, 15.4 GiB RAM and CPython 3.12.3, one offline worker replayed 100,000 calls and two million repeated-text events in 97.88 s with zero processing errors and without SQLite writes. The Phase 4 varied replay reached 1,338 events/s. The varied live SQLite runs used 250 calls of 20 events per profile. The established profile reached 485 events/s at 2.45 ms p95 alert commit. Contextual reached 380 events/s and 3.74 ms. A fresh credential-free install and sample took 41.77 s. A historical forced Docker rebuild took 212.7 s as downloads slowed.

## 7. Trade-Off Analysis and Scalability Limits

On 64 frozen synthetic cases, contextual strict recall was 62.5% versus 37.5% for the established profile, with 25.0% versus 9.4% FPR. The established profile remains the default. On 24 matched cases, the existing hybrid used two captured Groq responses, with 91.7% strict recall and five benign violations. Sending every local positive and projecting clean disagreements to review removed those flags but lost one strict unsafe detection and used 16 captures. Phase 4 retained the runtime policy and made zero provider requests. In Phase 5, a CPU NLI cascade detected 26/40 unsafe calls versus 27/40 for contextual TF-IDF on a separate synthetic cohort, with 11 versus 10 benign violations. NLI remained a research experiment. Independent human-authored evidence is pending. At the illustrative 10× traffic peak of 2,315 events/s, per-event SQLite writes and local scoring exceed measured live capacity. Partition ownership and batch durable commits would need new load tests.

## 8. AI Assistance Audit Log

OpenAI Codex (GPT-6 agent, exact serving model unreported) helped design, implement, test and document VoiceGuard. A probe of its original catalogue reproduced PASS on a payment without consent. Catalogue validation now enforces required applicability and regression tests exercise the reducer. The Phase 3 hosted study used Groq `openai/gpt-oss-120b`. Phase 4 initially assumed its validation capture used the current fingerprint. The older fingerprint excludes policy guidance, so the replay tool records that capture as withheld.

