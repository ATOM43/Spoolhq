# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130, T131, T132, T133, T134, T135, T136, T137, T138, T139, T140, T141, T142, T143, T145, T150, T156, T157, T158, T159, T160, T162, T163, T164, T165, T166, T167, T169, T170, T171, T172 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, a code map from SpoolHQ's own Graphify.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `feature`, `bug`, `context`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the Open project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), New work (a feature from a brief or a bug from a report, with screenshots), Add ticket by hand, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the gate that proves a bug (T146), a finished feature in `CONTEXT.md` (T144), pictures of an existing app (T147), the kind Clean up of New work (T151–T155), pictures of the pages for the reviewer (T148), small improvements (T149), the dogfood run (T53), release docs (T26).

## T171 · A setup ticket for existing code

Code without a test command can be planned. The first ticket adds install, lint and test for the Python, Node or Rust stack that is there, and the user approves its packages with the plan. What was declared before asks nobody; everything else waits for a person. Where it isn't possible, for example with Poetry, planning says why and leads to Settings. A real setup ticket was merged. Decisions 1009–1021; see [T171](docs/plan/T171-a-setup-ticket-for-existing-code.md).

## T172 · A line for a plan that stayed here

When the plan couldn't get into the repository at the start, for example because of uncommitted changes, the project now says so under its header, with the reason, until the plan is moved or the line is dismissed. The reason is a file in the run data, never in `project.yaml` or the repository. Decisions 1024–1025; see [T172](docs/plan/T172-a-line-for-a-plan-that-stayed-here.md).

## T169 · Group the tickets by feature

The Tickets tab can group by feature: id, title, state and "2 of 5 done", the newest first, done ones closed, and the tickets without a feature last. The choice is remembered per project on this computer, and a project without features looks as before. Long titles now break instead of widening the table. Decisions 1026–1030; see [T169](docs/plan/T169-group-the-tickets-by-feature.md).

## T167 · Discarding a feature puts the UI draft back

A feature's design run now keeps `UI.md` and its record aside first. Discarding the feature puts both back byte for byte, or removes them when there were none, in one step with its brief and drafts. A `UI.md` that you edited is named in the question, like an edited ticket. What was kept goes after an approval and after a plan of the whole product. Decisions 1031–1037; see [T167](docs/plan/T167-discarding-a-feature-puts-the-ui-draft-back.md).

## T145 · Report bug

A bug is the second kind of New work: what happened, what should have happened and how to get there, kept as `bugs/B01-<slug>.md`. It is planned without `CONTEXT.md` and without a design run. The ticket names the cause, its first item states the expected behaviour, and another asks for a test that fails today. `spool bug` does the same as `spool feature`. A real run found both places of a mistake. Decisions 1038–1047; see [T145](docs/plan/T145-report-bug.md).
