# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65 and the T43 and T48 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T62 · allow_deletions is the only route, and a bad glob is fixable

The test guard's "Done when" exemption is gone: a deleted test file, a removed test or an added skip or focus marker passes only under an `allow_deletions` glob, and when "Done when" names it the message points there. A drafted ticket's form adds, edits and removes globs, showing each one's problem as it is typed. Decisions 502–504. Full note: [T62](docs/plan/T62-allow-deletions-is-the-only-route-and-a-bad-glob-is-fixable.md).

## T57 · Drawer refetch, planner prompts, and one shared glob fixture

The drawer refetches a not-ready attempt artifact and shows "waiting for the result" or "not run" from the attempt's live events. Both planner prompts say a ticket removing a test from a kept file declares it in `allow_deletions`. `shared/glob-cases.json` drives the same glob tests in the daemon and the frontend. Decisions 501 (amended), 505–506. Full note: [T57](docs/plan/T57-the-drawer-stops-caching-the-not-ready-gates-result.md).

## T63 · Progress notes live in ticket files; PROGRESS.md gets short entries

All 80 progress entries moved verbatim into their tickets' plan files under `## Progress`, or into `docs/plan/unticketed.md`; a throwaway script found each byte for byte, exactly once. `docs/progress-archive.md` is gone: the oldest entry is now deleted. `scripts/check_plan.py` checks the entry count, the 80-word cap and each ticket's `## Progress` section. Generated projects keep their old layout. Decisions 507–509. Full note: [T63](docs/plan/T63-progress-notes-live-in-ticket-files.md).

## T64 · The same notes layout in managed projects

Managed projects now match SpoolHQ's own layout: at merge the run note's full text goes to `docs/progress/T<NN>.md` and its new required summary, at most 80 words, becomes the `PROGRESS.md` entry; a sixth entry deletes the oldest, and nothing is archived. A missing or long summary is a retry naming the limit and count. The notes check enforces five entries, 80 words and each progress file. The fastapi-react template starts this way. Decisions 510–513. Full note: [T64](docs/plan/T64-the-same-notes-layout-in-managed-projects.md).

## T65 · A disconnected websocket must not raise on close

Leaving a project mid-handshake made Rust drop the accepted socket before its auth message; the daemon counted that as a bad token, closed 4401 on a gone socket, and the close raised. Now a pre-auth disconnect is a debug-level disconnect, and every close in the events router tolerates a vanished client. Bad tokens still get 4401. Restarts keep the token, and Rust re-reads it per connection, so streams reconnect. Decisions 514–515. Full note: [T65](docs/plan/T65-a-disconnected-websocket-must-not-raise-on-close.md).
