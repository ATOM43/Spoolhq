# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T103, T104, T105, T106, T107, T108, T109, T110, T111, T112, T113, T114, T115, T116, T117, T118, T120, T121, T122, T123, T124, T125, T126, T127, T128, T129, T130, T131, T132, T133, T134, T135, T136, T137, T138, T139, T140, T141, T142, T143, T145, T146, T150, T151, T156, T157, T158, T159, T160, T162, T163, T164, T165, T166, T167, T169, T170, T171, T172, T173 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, app shell, acceptance, file size, test guard, coverage, secret scan, bug proof), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, a code map from SpoolHQ's own Graphify.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `feature`, `bug`, `context`, `audit`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the Open project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), New work (a feature from a brief or a bug from a report, with screenshots), Add ticket by hand, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), a finished feature in `CONTEXT.md` (T144), pictures of an existing app (T147), the kind Clean up of New work (T152–T155, T174), pictures of the pages for the reviewer (T148), small improvements (T149), the dogfood run (T53), release docs (T26).

## T167 · Discarding a feature puts the UI draft back

A feature's design run now keeps `UI.md` and its record aside first. Discarding the feature puts both back byte for byte, or removes them when there were none, in one step with its brief and drafts. A `UI.md` that you edited is named in the question, like an edited ticket. What was kept goes after an approval and after a plan of the whole product. Decisions 1031–1037; see [T167](docs/plan/T167-discarding-a-feature-puts-the-ui-draft-back.md).

## T145 · Report bug

A bug is the second kind of New work: what happened, what should have happened and how to get there, kept as `bugs/B01-<slug>.md`. It is planned without `CONTEXT.md` and without a design run. The ticket names the cause, its first item states the expected behaviour, and another asks for a test that fails today. `spool bug` does the same as `spool feature`. A real run found both places of a mistake. Decisions 1038–1047; see [T145](docs/plan/T145-report-bug.md).

## T146 · A bug ticket proves the bug

A bug's ticket has one more gate, "Bug proof". SpoolHQ puts the test files that the ticket changed on the code without the fix and runs them there. When they pass, the ticket goes back. When one fails, the reviewer judges whether it fails because of the bug. What can't be decided never stops a ticket by itself. Other tickets work as before. A real bug was fixed and merged this way. Decisions 1048–1057; see [T146](docs/plan/T146-a-bug-ticket-proves-the-bug.md).

## T151 · The audit: what code measures

`spool audit run` looks at the last commit without a model: file sizes, secrets, import cycles, install, lint, tests and coverage. Each part says why when it can't be measured, and stops nothing. Findings keep their id, so the next audit says what is new, gone and left. Nothing in the repository changes, and no secret's value is kept. Secrets in git's history became T174. Decisions 1058–1068; see [T151](docs/plan/T151-the-audit-of-a-repository.md).

## T173 · The audit: what an agent reads

After measuring, the planner's agent reads the 40 worst files, which code picks, and reports faults with a quote that code looks up in the commit. It also proposes the structure to aim for. You leave findings out and confirm the structure, and later audits keep both. In a messy test project it found all ten planted faults, with and without the code map. SpoolHQ's own repository wasn't measured yet. Decisions 1069–1080; see [T173](docs/plan/T173-the-audit-what-an-agent-reads.md).
