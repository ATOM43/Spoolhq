# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T73, T75, T76, T78, T79, T81–T85, T87, T88, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T110, T112, T113, T114 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T112 · A repo's own notes files are never rewritten

A repo with its own `PROGRESS.md`, `DECISIONS.md`, `docs/progress/` or `docs/decisions/` keeps them byte for byte; SpoolHQ's notes then live together in `docs/spoolhq/`, chosen from main's commit, never by a branch. The flat-notes conversion, which blocked such repos, is gone. Agents may edit the repo's own notes, never SpoolHQ's. The prompt shows both sets of decisions apart, and the New project dialog and `spool init` say where the notes go. Decisions 726–728; see [T112](docs/plan/T112-a-repo-s-own-notes-files-are-never-rewritten.md).

## T94 · Cases the authoring rules refuse are withdrawn and shown

An acceptance case on main that a case rule refuses no longer runs: its item goes to the reviewer, the file stays as it is, and the run log, `spool runs show`, the drawer and the unattended summary name it. In a file a person edited, only cases that can never pass are withdrawn. `{}` in an expected response is refused. A refused case in the second authoring answer is dropped, not holding the ticket. Decisions 729–732; see [T94](docs/plan/T94-cases-the-authoring-rules-refuse-are-withdrawn-and-shown.md).

## T113 · The reviewer can use the coverage report as evidence

An item that states a coverage figure can now be met or not met on the coverage report alone; for any other item code refuses it. Before the gates run in a worktree the old report is deleted, never one git tracks or outside the worktree, so only a report from this gate run is offered. The ticket's test code can still make it lie. An authoring answer with an emoji is accepted. Decisions 733 and 734; see [T113](docs/plan/T113-the-reviewer-can-use-the-coverage-report-as-evidence.md).

## T79 · Every role's agent is checked before a run, and losing one pauses it

A run starts, resumes or is unblocked only when the planner, implementer and reviewer can all run; the refusal names the role and the fix and changes nothing. Planning needs only the planner. A backend lost during a run pauses it, keeps the work and uses no retry, so an unattended run no longer blocks every ticket. `spool agents --project` shows each role as ready or not. All three backends stay supported. Decisions 735–737; see [T79](docs/plan/T79-every-role-s-agent-is-checked-before-a-run-and-losing-one-pauses-it.md).

## T114 · Items the reviewer can't verify no longer stop an unattended run

The reviewer and the block resolver now get the project's spec, which says what an item means and is never evidence. The resolver's folder is under the SpoolHQ home, so Codex accepts it. With `unverified_items` in `run.unattended_allow`, off by default, a ticket whose only open items couldn't be verified merges and is marked; a failed gate, a "not met" item or a scope finding is never waived. The planner writes values out. Decisions 738–740; see [T114](docs/plan/T114-items-the-reviewer-can-t-verify-no-longer-stop-an-unattended-run.md).
