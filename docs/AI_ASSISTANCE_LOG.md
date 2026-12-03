# AI assistance log

OpenAI Codex (GPT-6 agent, exact serving model unreported) read the brief and PDF, designed the event contract, and is implementing and verifying the repository. The candidate should independently review the policies, run the tests and rehearse the defense. Hosted evaluation remains disabled during development.

## Catalogue validation error

The first AI-generated policy model typed `applicable_events` as identifiers while the bundled integrity policy used the documented wildcard. Initial pytest collection failed because `*` does not match the ID pattern, so a clean startup could not load its default policies. Codex diagnosed the failure from the Pydantic error and changed the field to accept actual event types and an explicit wildcard. `test_integrity_policy_accepts_the_catalogue_wildcard` checks the packaged catalogue. The test run discovered this defect.

## Confusion matrix error

The first evaluation passed sets of detected policies into a confusion-matrix helper. Python's `and` returned a set in one false-positive branch, so evaluation and the default sample failed with TypeError. The helper now converts both values to booleans before counting. `test_evaluation_counting_and_heldout_split` checks all four confusion-matrix outcomes with set inputs and exercises report generation. A CLI smoke run discovered this defect.

## Stale consent state

The first reducer recorded timestamp regression as an integrity finding and could still apply an older consent grant sequenced after revocation. AI review identified that it could affect exact authorization checks. The reducer now tracks a timestamp high-water mark and blocks regressing authorization grants, identity verification and escalation acknowledgments. `test_stale_grant_cannot_restore_consent_after_revocation` verifies the correction.

## Provider exception lost its failure code

The first hosted adapter implemented `ProviderError` as a frozen dataclass. HTTPX's stream context manager updates exception traceback information during unwinding. Mocked 429 and 503 responses reached a generic evaluator failure stage, losing retry and outage classification. Codex diagnosed this from the failed mock HTTP tests and changed the class to a normal exception. `test_mock_groq_http_retry_redaction_and_transcript_instructions` and `test_provider_outage` cover both cases.

## Hosted model identifier validation

The initial hosted settings reused a call identifier type, which rejects the slash used in documented Groq model names. The final adapter review found this mismatch. Hosted settings now accept a bounded provider model name, and the mock HTTP test verifies that a namespaced model reaches the outbound request. [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs)

## Candidate review

The simulation trust boundary, hybrid policy, deployment trade-offs and experimental methodology were developed with Codex assistance. The candidate should independently replay the tests, inspect the reported errors and fixes, confirm the submission identifiers and practice explaining the architecture and experiments.

