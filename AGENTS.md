# VoiceGuard development

- Keep authorization and ordering in the shared core. API handlers and adapters validate, bind trust, and delegate.
- Preserve per-call isolation, scoped consent, deterministic decision precedence, idempotency, and the requirement for complete evidence before PASS.
- Keep the default sample offline. Use synthetic data only. Bind producer trust outside event payloads.
- Run `uv run --locked pytest`, `uv run --locked ruff check .`, and `uv run --locked voiceguard sample`.
- Keep benchmark commands, machine details, and measured outputs together. Update docs/IMPLEMENTATION_STATUS.md and record actual AI errors in docs/AI_ASSISTANCE_LOG.md.
- Do not push, publish assessment material, or send transcripts to a provider without authorization.

