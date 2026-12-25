# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T122 · Delete a project

A project can be deleted from its card on Home, at the end of its Settings tab, and with `spool project delete`, also when it doesn't load. Its worktrees, marked branches, run log, workspace and caches go; the repository stays unless you tick the box and type the name, and only when nothing else uses its folder. It is refused while something works on the project, and what can't be deleted is named. Decisions 778 and 779; see [T122](docs/plan/T122-delete-a-project.md).

## Reviews build on each other

A review could reject as out of scope what an earlier one had asked for, and two problems between the same files counted as no progress. Reviewer and implementer now get what earlier reviews of the ticket asked for, code never counts those files as out of scope, and a product problem only ends a ticket through the review retries. The resolver may write a note when only such problems are open. Decisions 781–783; see [unticketed](docs/plan/unticketed.md).

## T123 · The plan chooses the template of an empty project

A project from an empty repository can be planned from its spec alone. A short read-only run picks a built-in template, the draft shows it with the reason, and approving commits it, sets the commands and readies the tickets, or changes nothing. The user's files and settings stay. When none fits, the message says why. Decisions 784–787; see [T123](docs/plan/T123-the-plan-chooses-the-template-of-an-empty-project.md).

## T124 · A stack without a template

When no template fits, the plan names Python, Node or Rust and the packages. Approving sets fixed `just` commands and approves those packages for the first ticket, which builds the skeleton. That ticket alone may start without an install and add its justfile and manifests without a person; any other package, or a file that changes where packages come from, asks. Decisions 788–791; see [T124](docs/plan/T124-a-stack-without-a-template.md).

## T104 · The planner assigns screens to tickets

With a UI spec, each planned ticket says in fields which screens it builds, and one says that it builds the app shell. Code checks them, adds a missing dependency on a new shell, and asks once more for a screen nobody builds. The draft is checked again against `UI.md` as it is now: an unknown screen blocks approval, the rest are warnings. The drawer, the banner and `spool plan show` show it. Decisions 792–794; see [T104](docs/plan/T104-the-planner-assigns-screens-to-tickets.md).
