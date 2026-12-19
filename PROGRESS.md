# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T73, T76, T78, T81–T85, T87, T88, T91, T92, T96 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T87 · The origin is never a push target, and T88 · repo docs are read safely

Inspect no longer fills the remote from `origin`: the dialog offers it and, once chosen, names the branch and `owner/repo` each merge is pushed to; `branch_notice` warns of a non-default branch. The prompt's `CLAUDE.md`, `PROGRESS.md` and `DECISIONS.md` come from the worktree, skip symlinks and stop at 1 MB, each noted. Decisions 657–659. Full notes: [T87](docs/plan/T87-the-origin-is-never-a-push-target-by-default.md), [T88](docs/plan/T88-repo-docs-are-read-safely-from-the-worktree.md).

## T90 · A declined acceptance item is never a pass

`gate_checked` now skips items the case file declined, so a `gate:acceptance` item no case covers goes to the reviewer as an ordinary item (decision 635 needs file evidence) instead of counting as met. Items with cases are unchanged. The gate's command reads `N items with cases, M declined and left to the reviewer`. Decision 660; see [T90](docs/plan/T90-an-unchecked-acceptance-item-is-never-a-pass.md).

## T91 · A provider overload pauses the run instead of blocking the ticket

Claude Code and the Agent SDK report an overload in the result's `api_error_type`/`api_error_status`; Codex only in prose, so it still blocks. An overloaded attempt is `interrupted` (class `provider_overloaded`), spends no retry and skips the no-progress check; the run resumes by itself after 5, 15 and 45 minutes, then waits for a person (`limits.max_overload_resumes`, default 3). The Run tab shows the reason with Resume now. Decisions 661–663. See [T91](docs/plan/T91-a-provider-overload-pauses-the-run-instead-of-blocking-the-ticket.md).

## T92 · An acceptance case's expected list matches item by item

An expected `json` value now matches by one rule: lists by length and position, objects by the keys they name, scalars by value and type (`1` ≠ `1.0`). A mismatch names the path and both values, quoting up to 400 characters, marked when cut. The authoring prompt no longer asks for whole lists. T11's cases pass on a fresh database; the gate's reused `app.db` still breaks reruns. Decision 664; see [T92](docs/plan/T92-an-acceptance-case-s-expected-list-matches-item-by-item.md).

## T96 · Each acceptance run starts from an empty database

Acceptance, smoke and the contract check's `start` each give the app a new, empty `SPOOLHQ_DATA_DIR` in the temp folder, removed however the gate ends; the worktree's data is never touched. It is now template contract, and `fastapi-react` keeps its database there. A successful `before` write that leaves it empty makes acceptance `not_checked`. T11's counting case passes twice in a row. Decisions 665–668; see [T96](docs/plan/T96-each-acceptance-run-starts-from-an-empty-database.md).
