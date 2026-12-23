# Progress

The five newest entries, newest at the bottom, each at most 80 words. A ticket's full note is in its plan file under `## Progress` ([docs/plan/](docs/plan/README.md)); when a sixth entry arrives, delete the oldest.

## What exists

Built: T01–T25, T27–T52, T54–T73, T75, T76, T78, T81–T85, T87, T88, T91, T92, T93, T96, T97, T98, T99, T100 and the T43, T48 and T97 follow-ups. Code layout: [docs/architecture.md](docs/architecture.md).

- **Daemon** (`daemon/`, package `spoolhq`): projects and their `project.yaml`, Markdown tickets, scheduler, SQLite run log and events, a git worktree per run, agent backends (`claude-code-cli`, `codex-cli`, `claude-agent-sdk`, `FakeRunner`), context pack, notes written at merge, quality gates (install, lint, test, smoke, acceptance, file size, test guard, coverage, secret scan), reviewer, run loop with merge policy, planner and ticket drafting, Copier templates, GitHub delivery, ClickUp tracker sync, keychain secrets, optional Graphify code map.
- **API and CLI**: REST with one error format, ETags and WebSocket events with replay; `spool serve`, `init`, `project`, `tickets`, `plan`, `run`, `runs`, `coverage`, `review`, `gates`, `prompt`, `templates`, `agents`, `worktrees`, `github`, `secrets`, `tracker`.
- **Desktop** (`desktop/`, Tauri 2 + React): Home with Needs you, the New project dialog, Settings, and the project panel (Spec, Tickets with plan review and the ticket drawer, Run with live run, gates, review, diff and past runs, Settings), Add ticket with planner drafts, the tracker sync line.
- **Packaging and tooling**: the `spool` sidecar, tray, installers on `v*` tags with a signed update feed and in-app updates ([docs/packaging.md](docs/packaging.md)); `justfile`, CI per area on Linux, macOS and Windows, ruff, mypy strict, import-linter, ESLint boundaries, 500-line limit, 85% coverage, `check_decisions.py`, `check_plan.py`; `just bench-score` ([docs/benchmarks/README.md](docs/benchmarks/README.md)).
- **Not built yet**: the tracker section and other project settings in the app (v0.2), the dogfood run (T53), release docs (T26).

## T99 · A passing case tells the reviewer, and a changed file can be read in full

An item with a case is checked by the gates when acceptance passed, `check:` marker or not, through the one `gate_checked`, naming gate and case in the prompt, `spool review` and the Review tab. The reviewer may read a changed file in full as evidence, must before a `not_checked` on it, and judges absence items from the file. The block message lists ways forward, no blame. Dogfood: 8 items newly gate-checked. Decisions 686–689; see [T99](docs/plan/T99-a-passing-case-tells-the-reviewer-and-a-changed-file-can-be-read-in-full.md).

## T99 follow-up · The reviewer, planner and drafter read on Codex

Codex has no `Read`, `Glob` or `Grep`, and the reviewer, planner and drafting prompts named them and forbade commands, so on Codex none could read the repository. Each prompt now says how to read for its backend; the reviewer's Codex wording also rules out git, which its worktree can't reach. A missing `shell_reads` renders Claude's wording. An `exec` that ran no command shows in the Run tab and `transcript.jsonl`. Live: item 3 `met` on `smoke.js:1-320`. Decisions 690–693; see [T99](docs/plan/T99-a-passing-case-tells-the-reviewer-and-a-changed-file-can-be-read-in-full.md).

## T75 · Tests run in the Codex sandbox; an interrupted command is reported as interrupted

Codex's network-off seccomp filter refused asyncio's self-pipe `sendto`, so `TestClient` hung (strace: `EPERM`, loop in `epoll_wait`). On Linux the implementer now gets Codex's deny-all network proxy, and each session first runs an egress check (DNS, TCP, HTTP) in that sandbox that fails the run if anything gets out. Exit above 128 is "interrupted by a signal after N s", apart from failures, in the prompt, Run tab and `spool runs show`. Re-score: 36 runs, 28 attempts. Decisions 694–697; see [T75](docs/plan/T75-the-agent-can-run-the-project-s-own-tests-in-the-sandbox.md).

## T100 · A case proves the whole item, or the item goes to the reviewer

Case files list each item's `assertions`; each case's `asserts` names those it proves. An item is gate-checked only when its cases cover all of them; otherwise the reviewer judges the rest, told what the gate proved. Files without assertions count as partly covered. Real re-score: 13 full, 1 partial, 83 declined; 8 items lose gate-checked status. A model's false claim still passes. Decisions 698–702; see [T100](docs/plan/T100-a-case-proves-the-whole-item-or-the-item-goes-to-the-reviewer.md).

## A named gate proves only the assertions it covers (unticketed)

An item's `gate_asserts` says which assertions a gate's passing proves; cover is one union with the cases' `asserts`. A command named beside another claim, or a `gate:<name>` marker, proves nothing by itself: the reviewer judges what is left. "`just test` passes" alone stays gate-checked. Re-score: 0 of 130 dogfood items change. The final prompt is barely measured: Codex's usage limit. Decisions 703–707; see [unticketed](docs/plan/unticketed.md).
