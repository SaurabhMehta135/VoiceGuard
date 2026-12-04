# Phase 6 statement and branch coverage

The repository suite collected 116 tests and finished with **115 passed, one skipped**. The skipped NLI test passed separately with the prepared DeBERTa files and optional environment. The baseline was 88 passed and one skipped. The existing Starlette/AnyIO warning remains. Coverage uses pinned `pytest-cov==6.2.1` from the development group with `coverage==7.18.0` in the lockfile.

```powershell
$env:COVERAGE_FILE = 'runtime/.coverage-phase6'
uv run --locked pytest --cov=voiceguard --cov-branch --cov-report=term-missing --cov-report=html:runtime/phase6-coverage-html --cov-report=json:runtime/phase6-coverage.json
```

Statement coverage measures executed source statements. Branch coverage measures executed control-flow destinations. Neither checks whether an assertion detects the relevant incorrect behavior. The total includes all package code and research entry points, with no project coverage exclusions. The terminal's combined percentage includes both statements and branches. The following table uses their separate JSON denominators.

| Module | Statements | Branches |
| --- | ---: | ---: |
| All package source | 2,073/3,460 (59.9%) | 462/1,016 (45.5%) |
| Runtime modules below | 1,399/1,579 (88.6%) | 337/450 (74.9%) |
| `engine.py` | 295/319 (92.5%) | 128/148 (86.5%) |
| `schemas.py` | 168/176 (95.5%) | 10/16 (62.5%) |
| `policy.py` | 61/66 (92.4%) | 11/16 (68.8%) |
| `service.py` | 151/170 (88.8%) | 49/68 (72.1%) |
| `storage.py` | 152/156 (97.4%) | 27/30 (90.0%) |
| `hosted.py` | 194/224 (86.6%) | 57/82 (69.5%) |
| `hosted_primary.py` | 71/79 (89.9%) | 20/28 (71.4%) |
| `semantic.py` | 79/97 (81.4%) | 11/22 (50.0%) |
| `privacy.py` | 17/17 (100.0%) | 0 branches |
| `api.py` | 165/228 (72.4%) | 21/36 (58.3%) |
| `config.py` | 46/47 (97.9%) | 3/4 (75.0%) |

Automated tests exercise identity, scope, revocation, ordered tool evidence, duplicate and late delivery, transactional rollback, interrupted-call recovery and trusted input. Phase 6 adds real SQLite coverage of provisional history, affirmative resolution, unresolved disagreement, exact historical run selection and alert commits during mocked inference. Wire tests cover malformed claims and responses, timeout, retry and overall budgets, outages and throttling.

Remaining uncovered branches include some malformed catalogue, lifecycle and schema variants, defensive provider response encoding and size limits, and API timeout and exception combinations. The optional `nli.py` measured 60.9% statement and 52.6% branch coverage in the core suite. The Phase 6 study measured 29.9% and 7.7%. The standalone live-load harness measured 0% under pytest and was executed separately for the reported SQLite trials. Those trials, the real Groq smoke and the network-disabled Docker sample are additional evidence outside these percentages. [Concurrent runs](CONCURRENT_LOAD_TESTING.md) · [Hosted smoke](HOSTED_PRIMARY_EVALUATION.md)
