# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T65 · A disconnected websocket must not raise on close

Leaving a project mid-handshake made Rust drop the accepted socket before its auth message; the daemon counted that as a bad token, closed 4401 on a gone socket, and the close raised. Now a pre-auth disconnect is a debug-level disconnect, and every close in the events router tolerates a vanished client. Bad tokens still get 4401. Restarts keep the token, and Rust re-reads it per connection, so streams reconnect. Decisions 514–515. Full note: [T65](docs/plan/T65-a-disconnected-websocket-must-not-raise-on-close.md).

## T67 · Run the declared smoke command as a gate

`project.yaml` and the template contract gain optional `format`, `smoke` and `start`. A smoke gate runs after `test`: passed, failed (a timeout names `gates.smoke.timeout_s`), skipped, or `not_checked` when none is declared, which never fails and is never a pass. The contract check requires `format` to pass and `start` to stay up 5 s. Decisions 522–526. Full note: [T67](docs/plan/T67-run-the-declared-smoke-command-as-a-gate.md).

## T68 · The fastapi-react template's smoke recipe

fastapi-react declares `smoke` and `start`. `just smoke` starts the API on a free port with a fresh database, seeds and reads back an item, loads the built frontend in headless Chromium, fails naming the first error, screenshots to `.smoke/` and stops what it started. Creation copies the optional commands into `project.yaml`; a workflow runs the recipe on three OSes. Decision 527. Full note: [T68](docs/plan/T68-the-fastapi-react-template-s-smoke-recipe.md).

## T69 · Criteria anchored to real values

The planner gets an evidence inventory (sample data, and an untemplated repo's test literals) and must give each ticket a "Done when" literal or a `needs_examples` reason. `unanchored_criteria` is a non-blocking plan warning, recomputed at approval; after two follow-ups it means neither, and only for tickets carrying the key. Decisions 528–536. Full note: [T69](docs/plan/T69-the-planner-writes-criteria-anchored-to-real-values.md).

## T76 · Unattended mode

`run.unattended` grants the person-only pauses (`review_required`, `diff_size`), holds tickets for the other rules unless `run.unattended_allow` names them, and lets `run all` carry on past held and blocked tickets. `run.budget_tokens` and `run.budget_minutes` pause the run; every stop records a summary of each ticket. The follow-up stores the session and makes budgets cumulative. Decisions 537–542, 517–521. Full note: [T76](docs/plan/T76-unattended-mode.md).
