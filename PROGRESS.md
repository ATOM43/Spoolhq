# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T70, T76, T78, T81–T83 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## Acceptance cases · Declined items in the gate; CLI approval writes cases

Re-measured on T70's dogfood plan after b41f021: 0 of 11 tickets get a case and all 11 are fully declined, because the pass now declines anything the ticket doesn't name instead of inventing an interface. `spool plan approve` now writes cases through the same selection and `author_plan` as the app, in the foreground. A partly checked gate names its declined items in its command and excerpt. Decisions 591–592. Full note: [unticketed](docs/plan/unticketed.md).

## T83 · The planner names the interface each ticket creates

Each generated ticket now carries an `## Interface` section (routes, commands, or "No external interface."), chosen by the planner, and the drawer, the context pack and the acceptance pass all receive it. A generated ticket without one shows as `undeclared_interface` and doesn't block approval. On a regenerated dogfood plan, 1 of 10 tickets gets real cases (T05); T04's pass failed on YAML. Decisions 593–596. Full note: [T83](docs/plan/T83-the-planner-names-the-interface-each-ticket-creates.md).

## Acceptance cases · No unfixed ids; declared commands count

A case may no longer write an integer id the ticket doesn't fix. `{{stepN.id}}` reads the same quoted or not, a command the ticket's Interface declares may be a case, the pass gets the sample data's names, and ticket bodies are parsed with LF endings. Re-measured: 2 of 10 tickets get cases (T03, T04), but T04's can't pass as written, since its steps return lists. Decisions 597–601. Full note: [unticketed](docs/plan/unticketed.md).

## Acceptance cases · A declared command must match exactly

Security fix: 599 allowed a declared command's prefix up to its first placeholder, so `uv run <script>` let a case run any program. Now a case's `argv` must equal a placeholder-free declaration token for token. A `{{stepN.id}}` from a list route, or a placeholder declaration, declines the item; an expected `json` list over three items needs the ticket's count; an id is fixed only in a path or after `id`. Decisions 602–605. Full note: [unticketed](docs/plan/unticketed.md).

## T78 · Define OpenAI-compatible endpoints in app settings

Custom OpenAI-compatible endpoints are defined once per machine in `~/.spoolhq/endpoints.yaml`, with the key in the keychain, a strict base-URL validator, and a Test that probes Reachable and Calls tools at 3 s. They have a Settings section and `spool endpoints [test]`. Codex 0.166.0 refuses `wire_api = "chat"`, so the default is `responses`. Projects don't use endpoints until T84. Decisions 606–611. Full note: [T78](docs/plan/T78-define-openai-compatible-endpoints-in-app-settings.md).
