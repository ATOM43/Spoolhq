### T27 · Agent roles, custom endpoints and contract suite

The shared parts every backend needs. Numbered T27 so existing IDs stay fixed. *Depends on: T09, T14 · 2 h*

- `project.yaml` picks a backend per role (planner, implementer, reviewer), with `agents.default` as the fallback.
- Each backend takes an optional `base_url` and `model`, so a local model server (for example Ollama) can be used later without code changes. Plain http only for localhost.
- One contract test suite every adapter must pass: recorded transcripts in CI, installed CLIs locally.
- `spool agents --project <name>` shows which backend each role uses.

Done when:

- [ ] Planner, implementer and reviewer can each use a different backend
- [ ] Each backend accepts a custom `base_url` and `model`
- [ ] The contract suite passes for every adapter

## Progress

## T27 · Agent roles, custom endpoints and contract suite

- `services/agents/backends.py`: a registry from backend name to factory `factory(base_url, model)`; only `claude-code-cli` is built in, and tests register fakes. `ClaudeCliRunner(base_url=…, model=…)` passes `ANTHROPIC_BASE_URL` in that child's environment and `--model` on its command line; without them, argv and environment are unchanged.
- `project.yaml`: `agents.default`, `planner`, `implementer` and `reviewer` are checked against the registry (so `codex-cli`, `gemini-cli` and `claude-agent-sdk` are refused until T30/T31). New `agents.backends.<name>.base_url` (http(s); plain http only to localhost; no credentials) and `.model`.
- The daemon builds each role's runner per project (`Agents.for_project`; `PlanJobs` for the planner); `spool plan generate` and `spool review` use the project's roles. `spool agents --project <name>` shows each role's backend, model and endpoint.
- `tests/services/agents/test_contract.py`: one suite over adapter cases (Claude Code through the fake binary, and `FakeRunner`, which gained `name` and `stall_s`): file created, denial logged, usage-limit pause, timeout, cancel, weighted usage.
- Docs: `agents.md` (roles and backends, local models with Ollama, contract suite), `project-yaml.md`, `planner.md`; DECISIONS 257–260. The opt-in real run passes with every role set explicitly.
