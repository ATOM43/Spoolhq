# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T73, T76, T78, T81–T85, T87, T88, T91, T92, T93, T96, T97, T98, T99 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T97 · The agent declares a dependency, SpoolHQ locks it

The agent edits manifests only. An attempt touching a lockfile is refused as `lockfile_edited` before the gates, the lockfile put back. A manifest change needs exact versions, then `new_dependencies` approval before anything resolves, then SpoolHQ runs the declared `commands.lock` outside the sandbox and commits the lockfiles as `SpoolHQ`. A failing install restores lockfiles from main and retries once; T12's real branch now recovers. `fastapi-react` declares `just lock`. Decisions 671–677; see [T97](docs/plan/T97-the-agent-declares-a-dependency-spoolhq-locks-it.md).

## T98 · A failed command is not a denial

Only a structured refusal is a denial: Codex's output matcher is gone, so a failed Codex command is a failure with its exit code and output. The retry prompt lists failed commands with a 1,500-character output tail and says "stay denied" only for Claude Code's real denials. Without sandbox network, `smoke` isn't offered. The Run tab and `spool runs show` count failures and denials apart. Dogfood re-score: 0 of 48 "denials" genuine. Decisions 678–681; see [T98](docs/plan/T98-a-failed-command-is-not-a-denial.md).

## Dependencies lock against the merge base (unticketed)

The lock check now compares the branch with main, so a dependency an earlier attempt left unlocked is locked before the gates; current lockfiles make no commit. The install stamp hashes manifests, so a manifest ahead of its lockfile runs install and its recovery. A missing `just lock` recipe blocks naming what to declare. Rejecting a hold puts back only the declined dependencies. Decisions 682–685; see [unticketed](docs/plan/unticketed.md).

## T99 · A passing case tells the reviewer, and a changed file can be read in full

An item with a case is checked by the gates when acceptance passed, `check:` marker or not, through the one `gate_checked`, naming gate and case in the prompt, `spool review` and the Review tab. The reviewer may read a changed file in full as evidence, must before a `not_checked` on it, and judges absence items from the file. The block message lists ways forward, no blame. Dogfood: 8 items newly gate-checked. Decisions 686–689; see [T99](docs/plan/T99-a-passing-case-tells-the-reviewer-and-a-changed-file-can-be-read-in-full.md).

## T99 follow-up · The reviewer, planner and drafter read on Codex

Codex has no `Read`, `Glob` or `Grep`, and the reviewer, planner and drafting prompts named them and forbade commands, so on Codex none could read the repository. Each prompt now says how to read for its backend; the reviewer's Codex wording also rules out git, which its worktree can't reach. A missing `shell_reads` renders Claude's wording. An `exec` that ran no command shows in the Run tab and `transcript.jsonl`. Live: item 3 `met` on `smoke.js:1-320`. Decisions 690–693; see [T99](docs/plan/T99-a-passing-case-tells-the-reviewer-and-a-changed-file-can-be-read-in-full.md).
