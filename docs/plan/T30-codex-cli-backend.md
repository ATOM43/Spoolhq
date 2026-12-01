### T30 · Codex CLI backend

Codex CLI behind the same interface. *Depends on: T27 · 2 h*

- Adapter for Codex exec mode with JSON events, mapping the policy onto Codex's own sandbox and approval settings through a per-run config, never the user's own.
- A policy part Codex can't enforce is refused with a clear message; no fallback to weaker modes.
- Usage with Codex's own cache weighting; usage limits pause the run.
- Check OpenAI's terms for driving Codex with a subscription login; record in DECISIONS.md.

Done when:

- [ ] The same ticket fixture runs end to end on Codex (recorded in CI)
- [ ] A backend that cannot enforce the policy is refused with a clear message
