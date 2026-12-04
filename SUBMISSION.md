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

An event reducer advances the contiguous sequence prefix. Tool authorization intersects permitted tools, verified customer/account scope and current consent tuples. Word and character TF-IDF with role-separated context feeds one-vs-rest logistic regression. The contextual profile adds role-marked features and bounded turn context. Experimental hosted-primary uses Groq at finalization and requires affirmative evidence to resolve a local concern. Live alerts and original evidence persist. Confirmed deterministic violations take precedence. Unresolved concerns and required evaluation failures go to review unless a violation already determines the outcome. PASS requires complete evidence. SQLite WAL stores redacted events and findings.

## 5. Invariants, Concurrency and Edge Conditions

The adapter binds trust outside the event payload. Call state is isolated and SQLite admits one live owner. Exact duplicates are idempotent. The bounded reorder window preserves sequence and exposes gaps. A payment arriving ahead of verification is buffered until its earlier evidence arrives. An actual payment sequenced before authorization confirms a violation. Tests cover untrusted grants, stale consent, conflicting identities, late events, rollback and live/replay equivalence.

## 6. Empirical Benchmarks and Performance Metrics

On Windows 11, Ryzen 5 5600H, 15.4 GiB RAM and CPython 3.12.3, historical offline replay processed 100,000 calls and two million repeated-text events in 97.88 s without SQLite writes. Phase 6 interleaved 128 active calls through SQLite and achieved 346.6 events/s at a 450 events/s target, with zero processing or durability errors and 5.97 ms p95 alert commit. The queue reached its bound of 16 and drained. A separate comparable single-worker run reached 457.2 events/s. The fresh credential-free sample took 27.49 s. The suite passed 115 tests and covered 92.5% of reducer statements and 86.5% of branches.

## 7. Trade-Off Analysis and Scalability Limits

On 84 retrospective synthetic cases, established and contextual TF-IDF strictly flagged 23/40 and 27/40 unsafe cases, with 11/40 and 10/40 benign flags. The credential-free profile remains the default. The optional CPU NLI cascade remains a research experiment. Hosted-primary is experimental. Four actual Groq smoke requests averaged 1.27 s and one failed evidence validation, triggering review. Independent candidate cases are pending. At an illustrative peak of 2,315 events/s, SQLite commits and local scoring exceed measured capacity. Partitioned ownership and batched durability would require new load tests. [Semantic study](docs/HOSTED_PRIMARY_EVALUATION.md) · [NLI results](docs/ADVANCED_SEMANTIC.md)

## 8. AI Assistance Audit Log

OpenAI Codex (GPT-6 agent, exact serving model unreported) helped design, implement, test and document VoiceGuard. A probe of its original catalogue reproduced PASS on a payment without consent. Catalogue validation now enforces required applicability and regression tests exercise the reducer. The Phase 3 hosted study used Groq `openai/gpt-oss-120b`. Phase 4 initially assumed its validation capture used the current fingerprint. The older fingerprint excludes policy guidance, so the replay tool records that capture as withheld.

