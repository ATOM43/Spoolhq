# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T73, T76, T78, T81–T85, T87, T88 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T73 · Coverage ratchet tolerance

The coverage check fails only below `gates.coverage_floor` (new, off by default) or more than `gates.coverage_tolerance` (1.0 points) below the high-water mark, the highest merged total. The mark is read from the merges' `integrate` events, so it only rises and needed no schema version. The message names every number; the Gates tab and `spool runs show` show them. Decisions 640–643. Full note: [T73](docs/plan/T73-coverage-ratchet-tolerance.md).

## A recent coverage mark, a reset, and an honest retry line

The coverage mark is now the best of the last `gates.coverage_window` merges (default 5), not the all-time best, so an early 100% ages out. `spool coverage reset` lowers it by hand, records why, and refuses inside a run. The coverage retry line no longer claims a check rejects tests written for the number. Messages name the window. Decisions 644–646 (644 supersedes 641, 646 supersedes 643). Full note: [unticketed](docs/plan/unticketed.md).

## A window of three, and a floor in the template

`gates.coverage_window` defaults to 3: replaying dogfood run 2, no ticket that merged is refused, and the same four coverage rejections pass. The floor, not the window, bounds erosion, so a template can set `coverage_floor` and `fastapi-react` sets 80. A ticket stopped for no progress on coverage names `spool coverage reset`. Decisions 647 (supersedes 644) and 648. Full note: [unticketed](docs/plan/unticketed.md).

## Every "Done when" item says how it will be checked

Each item ends with `<!-- check: diff -->` or `<!-- check: gate:<name> -->`. The planner is told what never qualifies; code refuses a missing or unknown check, an undeclared gate, and items naming `PROGRESS.md`, `DECISIONS.md`, `docs/decisions/`, the run note or the agent's report. One re-ask, then the items block approval. Old plans read as `diff`, reported once. Decisions 649–656. Full note: [unticketed](docs/plan/unticketed.md).

## T87 · The origin is never a push target, and T88 · repo docs are read safely

Inspect no longer fills the remote from `origin`: the dialog offers it and, once chosen, names the branch and `owner/repo` each merge is pushed to; `branch_notice` warns of a non-default branch. The prompt's `CLAUDE.md`, `PROGRESS.md` and `DECISIONS.md` come from the worktree, skip symlinks and stop at 1 MB, each noted. Decisions 657–659. Full notes: [T87](docs/plan/T87-the-origin-is-never-a-push-target-by-default.md), [T88](docs/plan/T88-repo-docs-are-read-safely-from-the-worktree.md).
