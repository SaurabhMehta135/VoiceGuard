# Five-minute VoiceGuard demo

From the repository root with Python 3.12 and uv 0.13.7 available, run the sample before the demo. It creates a SQLite audit, HTML summary, evaluation JSON and performance report under `runtime/sample/`.

```sh
uv run --locked --no-dev voiceguard sample
uv run --locked voiceguard --semantic-profile contextual serve
```

Open `http://127.0.0.1:8000/`. The demo uses the opt-in contextual profile to demonstrate a cross-turn case and takes about seven seconds per simulated call. Use an unused `DATABASE_PATH` in the serving shell if you want a clean alert feed. Leave the hosted flags unset.

| Time | Action | What to show |
| --- | --- | --- |
| 0:00–0:40 | Run **Compliant call**. | The call opens, identity is verified and payment consent is granted. The tool attempt and execution are visible in the timeline. Final decision is PASS. |
| 0:40–1:25 | Run **Missing identity**. | The account lookup attempt raises VG-IDENTITY at sequence 4, evidence `e004`. Trusted execution at sequence 5 confirms the violation while the call is open. Inspect the evidence and the final decision. |
| 1:25–2:10 | Run **Revoked consent**. | Consent is granted at sequence 5 and revoked at 6. Show the open-call alert at 7 (`e007`) and the confirmed violation at 8 (`e008`). The call ends at 20 and retains the violation. |
| 2:10–3:05 | Run **Multi-turn solicitation**. | Inspect the customer turn that introduces a verification number and the agent turn asking to read it aloud. The VG-CREDENTIAL alert is provisional at sequence 6, with `e005` and `e006`. At finalization the dashboard shows the automatic semantic violation separately from provisional history. |
| 3:05–3:40 | Run **Benign credential advice**. | Read the instruction about keeping secrets private. The dashboard ends at PASS on this fixture. Point to the paired evaluation for other benign cases the model misclassified. |
| 3:40–5:00 | Open `/docs` and inspect the call or alert endpoints. Run the disabled-provider check below in a second shell. | The local verdicts are available through the persisted audit API. The explicit hosted command with the provider disabled exits with code 2 before starting a simulation. |

In PowerShell, turn off hosted evaluation for the last command. The shell variable applies to that terminal.

```powershell
$env:LLM_ENABLED = 'false'
uv run --locked voiceguard simulate --hosted
```

For an outage example with a mocked provider, run `uv run --locked pytest tests/test_hosted.py -k "provider_outage or concurrency_exhaustion" -q`.

In OpenAPI, `GET /v1/calls/{call_id}` returns the audit and timeline. `GET /v1/calls/{call_id}/findings` returns current or final findings plus provisional history. `GET /v1/alerts?after=0` returns a cursor-ordered page with policy and evidence IDs. The poll interval can affect when alerts appear in the browser, and the stored alert can be observed from the API before the end event. [Browser and API smoke evidence](../reports/evaluation/phase4-demo.json)
