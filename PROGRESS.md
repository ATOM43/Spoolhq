# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T103 · The design run writes the UI spec draft

Before the planner, a read-only agent now writes one UI spec for the whole plan to `UI.md` in the workspace, from the task, the repository and the screenshots in `docs/ui/references`. Code checks it and asks once more; without a valid spec planning stops. An edited draft is never overwritten, and unchanged inputs skip the run. `context.ui_spec: false` turns it off. Decisions 759–763; see [T103](docs/plan/T103-the-design-run-writes-the-ui-spec-draft.md).

## T111 · The design run starts from the existing UI

The design run describes the UI from the code: it gets the UI files and the routes that code found, and must account for each route. Of its last spec it sees only choices (ids, routes, assumptions, unbuilt screens), and code lists what changed since. Source files must be tracked, new screens reachable, and a merged UI change causes a new run. Checked with a real model. Decisions 764–770; see [T111](docs/plan/T111-the-design-run-starts-from-the-existing-ui.md).

## SpoolHQ's own lockfile commit is never out of scope

A ticket that adds a package could block on the lockfile SpoolHQ itself had committed, when its scope said not to edit it. The run loop now works out which lockfiles only SpoolHQ wrote, by commit hash; code drops the reviewer's findings on them and the prompt says to judge the manifest. New tickets get no rules about lockfiles. Decision 771; see [unticketed](docs/plan/unticketed.md).

## T121 · Planning runs beside the tickets, shows what it does, and can be cancelled

Nothing waits for the planner any more. Tickets run, merge and can be edited while it works; its new tickets are written under the ticket lock and give way when a number was taken. A panel above the list shows its steps with times, the agent's latest actions and the UI spec, and cancels it. The draft banner opens the UI spec too. Decisions 772–777; see [T121](docs/plan/T121-planning-runs-beside-the-tickets.md).

## T122 · Delete a project

A project can be deleted from its card on Home, at the end of its Settings tab, and with `spool project delete`, also when it doesn't load. Its worktrees, marked branches, run log, workspace and caches go; the repository stays unless you tick the box and type the name, and only when nothing else uses its folder. It is refused while something works on the project, and what can't be deleted is named. Decisions 778 and 779; see [T122](docs/plan/T122-delete-a-project.md).
