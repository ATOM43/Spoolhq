# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T104 · The planner assigns screens to tickets

With a UI spec, each planned ticket says in fields which screens it builds, and one says that it builds the app shell. Code checks them, adds a missing dependency on a new shell, and asks once more for a screen nobody builds. The draft is checked again against `UI.md` as it is now: an unknown screen blocks approval, the rest are warnings. The drawer, the banner and `spool plan show` show it. Decisions 792–794; see [T104](docs/plan/T104-the-planner-assigns-screens-to-tickets.md).

## Only product problems that matter send a ticket back

The reviewer labels each product problem `main` or `edge` and says when someone runs into it. Code sends back only `main` ones; a missing label counts as `main`. Edge cases are kept as follow-ups of the merged ticket: `spool run follow-ups`, the API, the review panel, the drawer and the Tickets tab. A block names only what the resolver did since a person last acted. Decisions 795–797; see [unticketed](docs/plan/unticketed.md).

## A paused or interrupted run can be resumed after a restart

A run paused by a usage limit or an overload stays paused when SpoolHQ closes, and continues by itself after the restart; one paused by the user waits. Home's Resume continues the interrupted run instead of starting its ticket. The project header and the Run tab show an interrupted run with Resume and Discard. Quitting the app no longer cancels a paused run. Decisions 798–801; see [unticketed](docs/plan/unticketed.md).

## T105 · Approval commits the UI spec and protects it

Approving a plan with a UI commits new screenshots, then the spec as `docs/ui/spec.md` and one file per screen, before the stack and the tickets. A missing or broken `UI.md` blocks approval. Finished screens keep their description unless the new spec has one. A ticket that changes the spec goes back. The approve dialog, API and CLI say what is committed. Decisions 802–806; see [T105](docs/plan/T105-approval-commits-the-ui-spec.md).

## T106 · Agents get the screens of their ticket

The implementer and the reviewer of a UI ticket get the shared sections of the approved UI spec and that ticket's screens, from the default branch. A clash that a user would notice sends the ticket back; a small one becomes a follow-up. The planner no longer copies the spec into tickets, a finished screen always keeps its description, and the reviewer also gets the repo's own decisions. Decisions 807–811; see [T106](docs/plan/T106-agents-get-the-screens-of-their-ticket.md).
