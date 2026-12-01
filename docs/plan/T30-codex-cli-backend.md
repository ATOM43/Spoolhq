### T30 · Codex CLI backend

Codex CLI behind the same interface. *Depends on: T27 · 2 h*

- Adapter for Codex exec mode with JSON events, mapping the policy onto Codex's own sandbox and approval settings through a per-run config, never the user's own.
- A policy part Codex can't enforce is refused with a clear message; no fallback to weaker modes.
- Usage with Codex's own cache weighting; usage limits pause the run.
- Check OpenAI's terms for driving Codex with a subscription login; record in DECISIONS.md.

Done when:

- [ ] The same ticket fixture runs end to end on Codex (recorded in CI)
- [ ] A backend that cannot enforce the policy is refused with a clear message

## Progress

## T30 · Codex CLI backend

- Step 0: with a custom `base_url`, SpoolHQ supplies the endpoint's credential (`services/agents/endpoint.py`): a dummy for localhost, else `SPOOLHQ_ENDPOINT_TOKEN_<BACKEND>` or the keychain (`spool secrets set endpoint:<backend>`); a remote endpoint without one is refused. Claude Code gets it as `ANTHROPIC_AUTH_TOKEN`, which outranks the claude.ai login, and never `ANTHROPIC_API_KEY`.
- `services/agents/codex_cli.py`, `codex_config.py`, `codex_stream.py` (new): `codex exec --json` under a per-run permission profile (`:workspace` for the implementer, worktree-only reads for the reviewer and planner, credential paths denied, no network), `approval_policy="never"`, `--ignore-user-config`, web search, apps, plugins, hooks and multi-agent off; registered as `codex-cli`. A policy part Codex can't enforce here is refused per role before starting. `process.py` (new) holds the process session both CLI adapters share.
- `AgentPolicy.role`; `BackendInfo.policy_parts`; `spool agents` shows Codex's parts per role and `codex login`.
- Tests: Codex in the contract suite, a run-loop ticket end to end on Codex, argv/profile/environment/refusal/stream tests, the opt-in real run (`SPOOLHQ_REAL_BACKENDS=codex`, not run: Codex isn't installed here).
- Docs: `agents.md` (custom endpoints, the Codex CLI section), `project-yaml.md`, `architecture.md`; DECISIONS 261–272.
