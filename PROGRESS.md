# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T65, T67–T73, T75, T76, T78–T85, T87, T88, T90, T91, T92, T93, T94, T95, T96, T97, T98, T99, T100, T101, T102, T110, T112, T113, T114, T115, T116, T117, T118, T120 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux for every push and on macOS and Windows every night, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T118 · The gates run in a sandbox (Linux)

On Linux every project command of a run (gates, install, lock, format repair, acceptance) runs under bubblewrap: it writes only the worktree, a cache and a private `/tmp`, can't read credentials or change `.git`, and only install and lock have the network. `gates.sandbox` opens more. A sandbox that can't start refuses or pauses the run, never falls back; macOS, Windows and `enabled: false` say there is none. Decisions 744–747; see [T118](docs/plan/T118-the-gates-run-in-a-sandbox-linux.md).

## T120 · The reviewer sees the whole product

The reviewer now gets the plan, the neighbouring tickets, the progress notes, the decisions and the code map, and reports where a change breaks, copies or contradicts the rest of the product. Code confirms both files. A problem goes back with its fix, or on to the open ticket that covers it while the merge goes on; no person is asked. The Review tab, the drawer and `spool review` show both. Decisions 748–750; see [T120](docs/plan/T120-the-reviewer-sees-the-whole-product.md).

## Linux CI on every push, macOS and Windows every night

A push to `main` now runs CI on Linux only. The new "Other systems" workflow runs macOS and Windows every night when `main` has changed, and by hand with `just ci-others`; pull requests and `v*` tags still run on all three. `just ci-wait` waits only for the push's runs and names the last "Other systems" result. Decisions 751 and 752; see [unticketed work](docs/plan/unticketed.md).

## T101 · Reference images reach a read-only agent

A read-only agent can be given PNG or JPEG files on all three backends: attached with `--image` for Codex, opened with Read for Claude Code and the Agent SDK. Unsafe files are refused when they go on the policy and again before a run starts. A real Codex run named the colours of a test picture; the other two are not checked with a real model yet. Nothing in the app uses it until T103. Decisions 753–755; see [T101](docs/plan/T101-reference-images-reach-a-read-only-agent.md).

## T102 · The UI spec format: parse, validate, select

One Markdown file can now describe the UI of a whole plan: shared rules plus one section per screen. `services/uispec/` reads it, reports every mistake at once with its line, compares it with the images that exist, and cuts out exactly what one ticket needs. Nothing uses it until T103. Decisions 756–758; the format is in [ui-spec.md](docs/ui-spec.md), see [T102](docs/plan/T102-the-ui-spec-format-parse-validate-select.md).
