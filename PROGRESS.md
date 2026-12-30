# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130, T131, T132, T133, T134, T135, T136, T137, T138, T139, T150, T156 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), moving a plan into the repository (T159), pausing over a network outage (T158), keeping the plan out of worktrees (T157), Open project and New work with its kinds Feature, Bug and Clean up (T140–T147, T151–T155), pictures of the pages for the reviewer (T148), small improvements (T149), the dogfood run (T53), release docs (T26).

## T150 · Approved tickets come from the repository

For development only, a project whose plan is in the repository now takes its approved tickets from the default branch's last commit and runs them. Their status and tracker reference stay on this machine; drafts stay in the workspace. A `.spoolhq/` over 2,000 files or 50 MB is refused before anything of it is read. The app names the right file in settings errors. Decisions 894–897; see [T150](docs/plan/T150-approved-tickets-come-from-the-repository.md).

## T156 · SpoolHQ's own commits reach GitHub

With a GitHub remote, every ticket with acceptance cases blocked, because SpoolHQ committed the cases to local main and never pushed them. Now cases, the UI spec, reference images and a chosen template are pushed before anything after them counts as done, and a failed push leaves this machine as it was. The user's own commits are still never pushed. A protected main is a known limit. Decisions 898–899; see [T156](docs/plan/T156-spoolhq-s-own-commits-reach-github.md).

## T137 · Approving and editing commit the plan, and agents can't change it

For development only, approving a plan in the repository is one commit, and so is editing a ticket, the spec or shared settings. Each is read back before it counts, pushed first with GitHub, and refused by file name when someone else changed the same file. A stop during approval never locks the project. In every project, an agent's change to `.spoolhq/` goes back and never merges. Decisions 900–907; see [T137](docs/plan/T137-approving-and-editing-commit-the-plan.md).

## T138 · "Done" comes from the repository

For development only, a ticket of a plan in the repository is done when its tag or progress note is in main's history, so every clone shows the same and none builds it twice. SpoolHQ fetches before a ticket starts. In every project, a tag that couldn't be pushed is pushed later and shown until then, and a ticket whose merge is gone from main says why it doesn't start. Decisions 908–916; see [T138](docs/plan/T138-done-comes-from-git-tags.md).

## T139 · Commands from a repository are confirmed

A repository with a plan in `.spoolhq/` opens with `spool init`, and nothing of it runs before the user confirmed its commands, in the app or with `spool project confirm`. A change by anyone else asks again and shows before and after. A run that meets one pauses without using an attempt; an unattended one goes on after the confirmation. Moving a plan became T159, since this got too big. Decisions 917–924; see [T139](docs/plan/T139-commands-from-a-repository-are-confirmed.md).
