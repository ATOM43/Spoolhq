# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130, T131, T132, T133, T134, T135, T136, T137, T138, T139, T140, T141, T150, T156, T157, T158, T159, T160, T162, T163 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, a code map from SpoolHQ's own Graphify.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `context`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the Open project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), New work with its kinds Feature, Bug and Clean up (T142–T147, T151–T155), the description of an existing project in the app (T164), pictures of the pages for the reviewer (T148), small improvements (T149), the dogfood run (T53), release docs (T26).

## T158 · A network outage pauses the run

When GitHub or a model's provider can't be reached, the run pauses and tries again by itself, after 1, 5, 15 and then every 30 minutes. It uses no attempt, keeps approved work and written acceptance cases, and survives a restart. After 12 hours the ticket blocks. A push whose answer was lost ends as one finished ticket. A start by hand without a network changes nothing. Decisions 941–947; see [T158](docs/plan/T158-a-network-outage-pauses-the-run.md).

## T140 · Open project

SpoolHQ says of any folder what it is: new, a project already, a repository with a plan, code, or without git. A repository with a plan opens through the API as with `spool init`. A new project's first commit is pushed, and its plan goes into the repository, unless the user keeps it on the machine; when that fails, the project stays. The dialog in the app became T163. Decisions 949–954; see [T140](docs/plan/T140-open-project.md).

## T163 · Open project in the app

"Open project" replaces "New project". A folder leads to the right next step: a new project, an existing repository, a teammate's plan, the project that is there already, the commands for a first commit, or the repository's own folder. The user chooses whether the plan goes into the repository; when it can't, the app says why. Nothing of a teammate's repository runs before its commands are confirmed. Replaces decision 954; see [T163](docs/plan/T163-open-project-in-the-app.md).

## T162 · SpoolHQ brings Graphify

SpoolHQ downloads its own Graphify once, when the first code map is wanted, and checks its SHA-256 before every use. The programs for four systems are built in this repository. On Linux it runs in a sandbox that shows it only the code. Without a map the work goes on and one line says why. `spool agents` and Settings show its state. One that the user installed is untouched. Decisions 955–960; see [T162](docs/plan/T162-spoolhq-brings-graphify.md).

## T141 · CONTEXT.md is drafted from the code

SpoolHQ describes what an existing project does today, from its code: `spool context draft|show|confirm` and the API. Code checks every path against the commit and lists what only the documentation claims. No agent gets the text before the user confirms it, and no plan is generated from it. In real runs it worked without documentation too. The app part became T164. Decisions 961–965; see [T141](docs/plan/T141-context-md-is-drafted-from-the-code.md).
