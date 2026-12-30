# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130, T131, T132, T133, T134, T135 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the plan in the repository beyond reading and running it (T137–T139), Open project, Add feature and Report bug (T140–T147), pictures of the pages for the reviewer (T148), small improvements (T149), the dogfood run (T53), release docs (T26).

## T132 · Claude Code runs any command inside its sandbox

An implementer on Claude Code or the Agent SDK may run any command in its worktree, so it deletes and moves files for real; the sandbox is the limit. Git is read-only for it, and SpoolHQ checks the worktree's `.git` before using git there. An environment variable that left the home folder writable in that sandbox is gone. More cloud logins are denied. Decisions 870–873; see [T132](docs/plan/T132-claude-code-runs-any-command-in-its-sandbox.md).

## T133 · A git repository made by an agent never runs code

A git repository that an agent or a check makes inside the worktree loses its `.git` before SpoolHQ's next git command there, so its config never runs code; its files are committed and the run goes on. The Run tab names what was removed. A submodule whose config changed, or an entry that can't be removed, blocks the ticket with the path. Decision 874; see [T133](docs/plan/T133-a-git-repository-made-by-an-agent-never-runs-code.md).

## T134 · The plan covers the whole task and proves it with real values

A plan says for every part of the task which "Done when" item proves it, or why none does; what it leaves out is listed with it. Declared routes and query parameters need an item, and tickets that read the user's data need a value from it. Data folders the task names need no setting. Open points are asked about once, then shown. The ticket size part was left out. Decisions 875–880; see [T134](docs/plan/T134-the-plan-covers-the-whole-task.md).

## T135 · The planner says what it understood, and sizes tickets by lines

A draft plan shows how the planner read the task before anyone approves it: what it assumed first, then what the task says, each with the parts it rests on. It never blocks anything. Tickets are sized by expected changed lines instead of hours; above 800 the planner is asked once to split. The UI spec's example is a library app instead of the benchmark's. Decisions 881–886; see [T135](docs/plan/T135-the-planner-says-what-it-understood.md).

## The next 14 tickets are filed (2026-12-30)

T136 to T149 are in the plan: the plan in the repository, Open project, Add feature and Report bug, pictures of the pages for the reviewer, and small improvements. T53 and T26 depend on more tickets. The plan now has 144 tickets and about 399 hours. No code changed; see [unticketed work](docs/plan/unticketed.md).
