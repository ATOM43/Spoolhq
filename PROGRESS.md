# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T127 · "No progress" compares what failed, and Rust tests are recognised

A retry stops the ticket only when it fails on the same tests with the same messages as the attempt before; durations, line numbers and the like don't count. The reason names the tests. Failing tests of `cargo test` and nextest are listed, with their panic messages kept in long output, and the retry prompt says which are fixed, new and still failing. The retry limits are unchanged. Decisions 832–835; see [T127](docs/plan/T127-no-progress-compares-what-failed.md).

## T128 · The implementer can build and test Rust projects

The implementer finds the crates the gates installed, read-only and offline, so `cargo test` works in its sandbox; a crates.io login is denied to it and to the gates. A `Cargo.lock` that cargo rewrote is put back by SpoolHQ and costs no attempt. An attempt whose agent could never run lint or test because packages were missing shows a warning. Checked with a real Codex run. Decisions 836–839; see [T128](docs/plan/T128-the-implementer-can-build-rust-projects.md).

## T129 · Fewer stops that need a person

A review round that solved everything asked before uses no retry; `limits.max_reviews` ends a ticket whose reviews always find something new. The resolver can send unfinished work back with a note, without changing the ticket. A new project's install brings what its tests need. A failed egress check pauses the run. Four limits are on the Settings tab. Decisions 840–845; see [T129](docs/plan/T129-fewer-stops-that-need-a-person.md).

## T130 · Unblock several tickets and carry on

Several blocked tickets are unblocked with one note, also during Run all; they wait in a queue, run in plan order, and Run all carries on. The header says whether one ticket or the plan runs. New projects start with your default backend and model, and a project whose agents can't start says why. At most 4 reviews and 2 resolver actions per ticket. Decisions 846–854; see [T130](docs/plan/T130-unblock-several-tickets-and-carry-on.md).

## T109 · The smoke check confirms the app shell on every page

In a project with a UI spec, the smoke command opens every page that has to be there and reports on it; the new `ui_shell` gate fails a finished page outside the shared app shell, with a second shell, or showing another screen, and names it. Unbuilt pages never fail, and a smoke command that reports nothing is "Not checked". `fastapi-react` writes the report. Agents are told the two markers. Decisions 855–859; see [T109](docs/plan/T109-the-smoke-check-confirms-the-app-shell.md).
