# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130, T131, T132, T133, T134, T135, T136, T137, T138, T139, T140, T141, T142, T143, T150, T156, T157, T158, T159, T160, T162, T163, T164, T165, T166 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, a code map from SpoolHQ's own Graphify.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `feature`, `context`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the Open project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), New work (a feature from a brief, with screenshots), Add ticket by hand, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the kinds Bug and Clean up of New work (T144–T147, T151–T155), tickets grouped by feature (T169), the UI draft after discarding a feature (T167), pictures of the pages for the reviewer (T148), small improvements (T149), the dogfood run (T53), release docs (T26).

## T164 · CONTEXT.md from the code, in the app

The Spec tab offers to describe an existing project from its code, shows the steps, and asks for a confirmation that says where the text is committed and pushed. Features that were shortened or left out are listed with their full text, in the app and the CLI, until the text is confirmed. A job that the CLI started shows too, and the run history names it. Decisions 966–967; see [T164](docs/plan/T164-context-md-from-the-code-in-the-app.md).

## T142 · Feature briefs, and planning one feature

A feature is a short brief, and `spool feature plan` makes draft tickets for only that, also while another ticket runs. Other tickets stay untouched. Approving commits brief and tickets together, and every clone shows the feature's state. The implementer, reviewer, resolver and case writer get the brief. Finished tickets cost the planner one line each. Discarding and the API routes became T166. Decisions 968–976; see [T142](docs/plan/T142-feature-briefs-and-planning-one-feature.md).

## T166 · Discard a feature, and the features' routes

`spool feature discard` removes a feature's draft brief and all its draft tickets, after a question that names the edited ones. Nothing approved and nothing in the repository changes, and another feature can be planned. Damaged briefs can be discarded too. The routes do what the CLI does, in the same words, and say why planning, editing or discarding isn't possible. Decisions 977–983; see [T166](docs/plan/T166-discard-a-feature-and-the-features-routes.md).

## T165 · The design run looks only at a feature's screens

For a feature the design agent gets the approved UI spec and answers only with the sections that change, or says why no screen does. Code puts them in; everything else stays byte for byte, and only those screens are work for the planner. Planning stops when an open ticket still builds one. Discarding doesn't restore `UI.md` yet (T167). Decisions 985–992; see [T165](docs/plan/T165-the-design-run-looks-only-at-a-features-screens.md).

## T143 · New work in the app

**New work** replaces Generate plan in every project that isn't new: describe a feature, add screenshots, plan it or save it for later, also while a ticket runs. The Tickets tab lists saved briefs, and the draft names its feature. A failed step loses no text and makes nothing twice. "Describe it" is gone. Grouping by feature became T169. Decisions 993–999; see [T143](docs/plan/T143-add-feature-in-the-app.md).
