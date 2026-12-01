# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T63 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T60 · Refuse bad deletion globs, and guard tests removed inside kept files

A draft's `broad_glob` problem now keeps the planner's globs and blocks Save until fixed, and a single draft saved through Add ticket sends its globs. For a kept Python test file the test guard counts `test_` functions and skip markers with `ast`, so a drop fails and a rename passes; JS/TS keeps the textual check. Decisions 496–499. Full note: [T60](docs/plan/T60-refuse-bad-deletion-globs-and-guard-tests-removed-inside-kept-files.md).

## T61 · Split Plan.md into an index and one file per ticket

Every ticket section moved verbatim from `Plan.md` to its own `docs/plan/T<NN>-<slug>.md`, each row's ID linking to it; `Plan.md` went from 1,109 to 203 lines, and a throwaway script confirmed the move byte for byte. `scripts/check_plan.py`, in `just lint`, keeps rows, files, estimates, totals and dependencies in step. Decisions 500–501. Full note: [T61](docs/plan/T61-split-plan-md-into-an-index-and-one-file-per-ticket.md).

## T62 · allow_deletions is the only route, and a bad glob is fixable

The test guard's "Done when" exemption is gone: a deleted test file, a removed test or an added skip or focus marker passes only under an `allow_deletions` glob, and when "Done when" names it the message points there. A drafted ticket's form adds, edits and removes globs, showing each one's problem as it is typed. Decisions 502–504. Full note: [T62](docs/plan/T62-allow-deletions-is-the-only-route-and-a-bad-glob-is-fixable.md).

## T57 · Drawer refetch, planner prompts, and one shared glob fixture

The drawer refetches a not-ready attempt artifact and shows "waiting for the result" or "not run" from the attempt's live events. Both planner prompts say a ticket removing a test from a kept file declares it in `allow_deletions`. `shared/glob-cases.json` drives the same glob tests in the daemon and the frontend. Decisions 501 (amended), 505–506. Full note: [T57](docs/plan/T57-the-drawer-stops-caching-the-not-ready-gates-result.md).

## T63 · Progress notes live in ticket files; PROGRESS.md gets short entries

All 80 progress entries moved verbatim into their tickets' plan files under `## Progress`, or into `docs/plan/unticketed.md`; a throwaway script found each byte for byte, exactly once. `docs/progress-archive.md` is gone: the oldest entry is now deleted. `scripts/check_plan.py` checks the entry count, the 80-word cap and each ticket's `## Progress` section. Generated projects keep their old layout. Decisions 507–509. Full note: [T63](docs/plan/T63-progress-notes-live-in-ticket-files.md).
