# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T70, T76, T78, T81–T85 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## Acceptance cases · A declared command must match exactly

Security fix: 599 allowed a declared command's prefix up to its first placeholder, so `uv run <script>` let a case run any program. Now a case's `argv` must equal a placeholder-free declaration token for token. A `{{stepN.id}}` from a list route, or a placeholder declaration, declines the item; an expected `json` list over three items needs the ticket's count; an id is fixed only in a path or after `id`. Decisions 602–605. Full note: [unticketed](docs/plan/unticketed.md).

## T78 · Define OpenAI-compatible endpoints in app settings

Custom OpenAI-compatible endpoints are defined once per machine in `~/.spoolhq/endpoints.yaml`, with the key in the keychain, a strict base-URL validator, and a Test that probes Reachable and Calls tools at 3 s. They have a Settings section and `spool endpoints [test]`. Codex 0.166.0 refuses `wire_api = "chat"`, so the default is `responses`. Projects don't use endpoints until T84. Decisions 606–611. Full note: [T78](docs/plan/T78-define-openai-compatible-endpoints-in-app-settings.md).

## T84 · A project picks an endpoint and runs use it

A role on Codex can name an endpoint from this machine's Settings and a model; `project.yaml` holds only those two strings. A run resolves it first and refuses, never falls back, when it is missing, `chat`, or keyless. Every `-c` value goes through one TOML helper; the key comes from `SPOOLHQ_ENDPOINT_KEY_<NAME>` or the keychain and reaches only the child's environment. Decisions 612–616. Full note: [T84](docs/plan/T84-a-project-picks-an-endpoint-and-runs-use-it.md).

## Local model turn and `just test` memory

A llama.cpp model's chat template refused Codex's second system message (HTTP 500); with a patched template served through `--chat-template-file`, a real implementer turn through SpoolHQ completed. `docs/agents.md` has the recipe. `just test`'s legs already run one after another and leak no processes on Linux; the daemon leg peaked at 5.6 GB with 24 workers, so `test-daemon` caps xdist at 8 (3.0 GB, same tests and coverage). Decisions 617–618. Full note: [unticketed](docs/plan/unticketed.md).

## T85 · A flag set on an action clears on every outcome

After Approve plan, the acceptance-case writer (a second `plan` run) read as "Planner is running" and disabled Run next and Run all. After a run ended, a refetch could cache `active: true` beside a `done` run, because the loop clears `active` after its last event. Busy state now follows the run's own status: `isRunLive` and `isPlannerRunning`. No daemon change. Decisions 619–621. Full note: [T85](docs/plan/T85-a-flag-set-on-an-action-clears-on-every-outcome.md).
