# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130, T131, T132, T133, T134, T135, T136, T137, T138, T139, T140, T141, T142, T143, T145, T146, T150, T151, T156, T157, T158, T159, T160, T162, T163, T164, T165, T166, T167, T169, T170, T171, T172, T173, T175, T176, T177, T178 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan, bug proof), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, a code map from SpoolHQ's own Graphify.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `feature`, `bug`, `context`, `audit`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the Open project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), New work (a feature from a brief or a bug from a report, with screenshots), Add ticket by hand, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), a finished feature in `CONTEXT.md` (T144), pictures of an existing app (T147), the kind Clean up of New work (T152–T155, T174), pictures of the pages for the reviewer (T148), small improvements (T149), the dogfood run (T53), release docs (T26).

## T177 · Acceptance cases don't depend on each other

Every acceptance case now starts with a freshly started app and an empty data directory. Cases that only read share one app. The agents that write and repair cases are told so. Older case files whose cases rely on each other now fail and need a repair. The file-size gate leaves out every file that the implementer may never change. Decisions 1092 and 1093; see [T177](docs/plan/T177-acceptance-cases-dont-depend-on-each-other.md).

## Run tab · Long text no longer stretches it

The transcript keeps its 60% and the details panel its 40%, whatever text arrives: a long command is cut with "…" and keeps its duration, and long paths wrap. In the header a long title is cut, with a tooltip, and the steps stay on one line, below the title when there is no room. Measured in a browser at three window sizes, on a live run and a past one; see [unticketed work](docs/plan/unticketed.md).

## T178 · Bigger tickets, as a setting

A planned ticket may have 2,500 changed lines instead of 800, and `context.max_ticket_lines` sets the limit per project. Hours no longer limit anything: an estimate is a note for people. Small tickets are judged by lines only. The implementer and the reviewer have more turns and time, and a long diff shows the code before the tests. Decision 1094; see [T178](docs/plan/T178-bigger-tickets-as-a-setting.md).

## Other systems · Job threads on Windows, and a shorter set there

Four tests failed on Windows because their stand-in refused every thread, also those that read git's output there. It now refuses only the job's own. Windows and macOS run the two longest tests with one error and one request, Linux with all, and the daemon job may take 70 minutes. Only Windows can confirm it. Decision 1095; see [unticketed work](docs/plan/unticketed.md).

## T176 · Effort per role

`agents.<role>.effort` sets how much a role's model thinks; without it nothing changes. SpoolHQ checks the level against the role's backend when `project.yaml` loads and refuses one with a custom endpoint. The Settings tab has a select for it, and Test uses it. A run stores which model and effort each agent started with, and the transcript shows them. Whether a model has the level isn't checked. Decision 1096; see [T176](docs/plan/T176-effort-per-role.md).
