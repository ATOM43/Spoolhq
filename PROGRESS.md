# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T69, T76, T81, T82 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T81 · The Claude Code backend sends an explicit model

Claude Code always gets `--model` (the role's, else `agents.backends.claude-code-cli.model`); with neither, the attempt refuses before the CLI starts. A rejected rate-limit event with an `errorCode` such as `credits_required` is an error naming the model, not a pause. Usage limits need a positive signal and keep exit code and stderr. A reset beyond `limits.max_usage_pause_h` (24) blocks. Decisions 550–554. Full note: [T81](docs/plan/T81-the-claude-code-backend-sends-an-explicit-model.md).

## T81 follow-up · Every adapter names its model

Codex and the Agent SDK now refuse a run without a role or backend model, as Claude Code does, naming `agents.backends.<backend>.model`. Only a known entitlement code (`credits_required`) turns a rejected rate-limit event into an error; an unknown code still pauses and is logged. The live Claude test checks that only commands outside the allowlist were denied, not how many. Decisions 555–558. Full note: [T81](docs/plan/T81-the-claude-code-backend-sends-an-explicit-model.md).

## Flaky tests · SDK timeout bound and `just ci-wait`

`test_a_timeout` gave a fake CLI one second to start and write a file, too little on a slow Windows runner; its four cases and Claude Code's `test_timeout` now allow 10 s and still check the timeout, not its duration. `just ci-wait` waits for the current commit's CI runs by ID from the full SHA, prints each run and job, and fails if any failed. Decisions 559–560. Full note: [unticketed](docs/plan/unticketed.md).

## T82 · Pick a model from a list, and test it

Each role's model is a typeable list: live from a custom endpoint's models route, else a versioned list shipped in the package and refreshed by releases. Test runs one turn outside the project and reports the model the backend used, flagging a mismatch; Codex reports none. It reuses `no_model` and `ENTITLEMENT_CODES` and returns only fixed messages. An empty model shows as a problem. Decisions 561–567. Full note: [T82](docs/plan/T82-pick-a-model-from-a-list-and-test-it.md).

## Model catalog · Verified live

Every shipped model was run through the Test route. Claude Code: Opus, Sonnet and Haiku 5.5 work; Fable 5.2 exists but needs credits. Codex (ChatGPT login): only `gpt-6-luna` and `gpt-5.6-luna` work; the five other names, including both `-sol` ones, were removed. `models.json` records each name's provenance. Live suggestions wait for the base URL to settle and abort stale requests. Decisions 568–570. Full note: [unticketed](docs/plan/unticketed.md).
