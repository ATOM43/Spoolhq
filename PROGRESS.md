# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T69, T76, T81 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T76 · Unattended mode

`run.unattended` grants the person-only pauses (`review_required`, `diff_size`), holds tickets for the other rules unless `run.unattended_allow` names them, and lets `run all` carry on past held and blocked tickets. `run.budget_tokens` and `run.budget_minutes` pause the run; every stop records a summary of each ticket. The follow-up stores the session and makes budgets cumulative. Decisions 537–542, 517–521. Full note: [T76](docs/plan/T76-unattended-mode.md).

## T80 · Unattended mode in project settings

The project Settings tab gains an Unattended section after Agents: a plainly labelled toggle, one confirmed checkbox per rule `run.unattended_allow` accepts, and the two ceilings, whose help says they stop new work, not spend, across a whole unattended Run all. Controls explain why they are disabled; one Save keeps T47's ETag, 412 and 422 handling. Home badges unattended projects beside the status chip. Decisions 543–545. Full note: [T80](docs/plan/T80-unattended-mode-in-project-settings.md).

## Flaky tests · Each test gets its own resources

The four reported flakes came from tests patching `subprocess`, `time` and `sys` for the whole xdist worker, a racy zombie check in a test helper, and the shared port 8000. Each test now patches only its own module (`tests.conftest.patch_module`) and binds an ephemeral port; a lint check blocks new shared-module patches. 100 runs after: no failures. Decisions 546–549. Full note: [unticketed](docs/plan/unticketed.md).

## T81 · The Claude Code backend sends an explicit model

Claude Code always gets `--model` (the role's, else `agents.backends.claude-code-cli.model`); with neither, the attempt refuses before the CLI starts. A rejected rate-limit event with an `errorCode` such as `credits_required` is an error naming the model, not a pause. Usage limits need a positive signal and keep exit code and stderr. A reset beyond `limits.max_usage_pause_h` (24) blocks. Decisions 550–554. Full note: [T81](docs/plan/T81-the-claude-code-backend-sends-an-explicit-model.md).

## T81 follow-up · Every adapter names its model

Codex and the Agent SDK now refuse a run without a role or backend model, as Claude Code does, naming `agents.backends.<backend>.model`. Only a known entitlement code (`credits_required`) turns a rejected rate-limit event into an error; an unknown code still pauses and is logged. The live Claude test checks that only commands outside the allowlist were denied, not how many. Decisions 555–558. Full note: [T81](docs/plan/T81-the-claude-code-backend-sends-an-explicit-model.md).
