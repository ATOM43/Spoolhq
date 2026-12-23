# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T73, T75, T76, T78, T81–T85, T87, T88, T91, T92, T93, T95, T96, T97, T98, T99, T100, T110, T112 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## A named gate proves only the assertions it covers (unticketed)

An item's `gate_asserts` says which assertions a gate's passing proves; cover is one union with the cases' `asserts`. A command named beside another claim, or a `gate:<name>` marker, proves nothing by itself: the reviewer judges what is left. "`just test` passes" alone stays gate-checked. Re-score: 0 of 130 dogfood items change. The final prompt is barely measured: Codex's usage limit. Decisions 703–707; see [unticketed](docs/plan/unticketed.md).

## T95 · The automatic block resolver

With `run.unattended` and the new `run.resolve_blocks` (off by default), an agent may resolve a blocked ticket by editing its "Done when" items or cases, or by a note: at most twice, never the same block again. Code checks the change by path and section. Each edit is its own commit; the item goes to the reviewer, the ticket stays marked and opens a pull request. No real resolver was run. Decisions 708–717; see [T95](docs/plan/T95-the-automatic-block-resolver.md).

## Auto-merge after a resolver fix, and whole items everywhere (unticketed)

`resolver_touched` in `run.unattended_allow` (off by default, a toggle in Settings) lets a ticket the resolver changed merge unattended; every other rule, the gates and the reviewer still stop it, it stays marked, and the summary names it. The reviewer, case-writing step, gates and drawer now read a wrapped "Done when" item whole. `spool review` uses the resolved wording. Pull requests with a resolver commit warn against squashing. Decisions 718–722; see [unticketed](docs/plan/unticketed.md).

## T110 · A repo's origin is never a push target by default

The New project dialog offers the origin with **Push to origin** and never fills it in. One line next to Create, in `spool init` and in Settings says what is pushed where. A `pushurl` pointing elsewhere now blocks creation, integration and every push, tag and branch deletion. Saved remotes stay. Logins in git URLs are never shown. Decisions 723–725; see [T110](docs/plan/T110-a-repo-s-origin-is-never-a-push-target-by-default.md).

## T112 · A repo's own notes files are never rewritten

A repo with its own `PROGRESS.md`, `DECISIONS.md`, `docs/progress/` or `docs/decisions/` keeps them byte for byte; SpoolHQ's notes then live together in `docs/spoolhq/`, chosen from main's commit, never by a branch. The flat-notes conversion, which blocked such repos, is gone. Agents may edit the repo's own notes, never SpoolHQ's. The prompt shows both sets of decisions apart, and the New project dialog and `spool init` say where the notes go. Decisions 726–728; see [T112](docs/plan/T112-a-repo-s-own-notes-files-are-never-rewritten.md).
