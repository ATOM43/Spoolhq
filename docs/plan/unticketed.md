# Unticketed work

Progress notes for work that has no ticket file in `docs/plan/`, oldest first, moved word for word from the old `PROGRESS.md` and `docs/progress-archive.md`.

## Restructure (before T04)

Structure only; no routes, commands, UI or security rules changed.

- Backend: `config`, `auth` and `logs` moved to `spoolhq/core/`; the API split into `api/routers/` (`health.py`, `version.py`) and `api/schemas/` (Pydantic `Health`, `Version`); empty `services/` packages for projects, tickets, scheduler, runs, git, agents, gates and tracker; `cli/` unchanged apart from imports.
- import-linter (dev only) checks three contracts — the layers, `core` importing nothing above it, and services free of FastAPI/Starlette/Typer/uvicorn — in `just lint`.
- Frontend: Feature-Sliced Design under `desktop/src/` — `app/` (entry, Query provider, router, global styles), `pages/home` and `pages/project-panel`, `widgets/top-bar` and `widgets/daemon-down-panel`, `features/daemon-status` and `features/open-settings`, `entities/daemon` (plus empty `project`, `ticket`, `run`), and `shared/` (`api`, `ui`, `lib`, `config`, `styles`). Every slice has an `index.ts`; tests sit next to their code.
- `eslint-plugin-boundaries` (dev only) enforces public-API-only, downward-only and no-sideways imports in `just lint`.
- Docs: `docs/architecture.md`; "Code structure" in `CLAUDE.md`; work directly on `main` (no branches or pull requests) in `CLAUDE.md` and `CONTRIBUTING.md`.

## Fixes

- git: SpoolHQ's git calls never run repository hooks (`-c core.hooksPath=<home>/hooks-disabled`, which must stay empty) and never sign (`commit.gpgsign`, `tag.gpgsign`, `tag.forceSignAnnotated` all false), closing a sandbox escape through a tracked hooks folder the agent can edit and a hang on signing prompts (DECISIONS 84–85).
- CLI forces UTF-8 on stdout/stderr: `spool` no longer crashes with `UnicodeEncodeError` on Windows when output is redirected (`spool plan check > out.txt`); the console script now points at `spoolhq.cli:main`, which reconfigures the streams before Typer runs (DECISIONS 58). Subprocess tests run the real CLI with `PYTHONIOENCODING=cp1252`.

## Chores

- graph: Graphify 0.9.92 code graph committed in `graphify-out/` (`GRAPH_REPORT.md`, `graph.json`, `graph.html`), with a "Code graph" section in `CLAUDE.md` (DECISIONS 86).
- tests: daemon tests moved (`git mv`) into folders mirroring `src/spoolhq/`, `services/git` fixtures in their own `conftest.py`, `FIXTURES_DIR` for shared data, `tests/test_layout.py` guarding the layout; 570 → 573 tests, no test logic changed (DECISIONS 87).
- audit: interrupted runs keep their worktrees, `~/.claude`, `~/.claude.json` and `CLAUDE_CONFIG_DIR` are denied to the agent's commands, `default_branch` must be a branch name, the event bus starts at the last stored id, the run summary keeps the end of the final message, proxy and CA variables reach `claude`, `spool serve --port` is gone, the CLI names a non-SpoolHQ server, Ctrl-C in `spool tickets edit` restores the file, shared helpers have one copy, and the stop sequence is tested (DECISIONS 118–126).
- refactor: `claude_cli.py` split into `claude_cli.py` + `claude_config.py`, `runs/log.py` into `log.py` + `rows.py`; `just lint` fails on a source file over 500 lines (`scripts/check_line_limit.py`, no exemptions) (DECISIONS 127).

## Chore · M1 findings

- The implementer no longer gets `install` (`Commands.for_implementer()`); the diff guard drops `.pnpm-store/`, `.npm/` and `.yarn/cache/` and blocks symlinks pointing outside the repo; the reviewer ignores sandbox placeholder files (with a new prompt snapshot); `.gitignore` ignores `.pnpm-store/`; DECISIONS 195–199.

## T29 · Show the commit and tag in spool run status after a merge (2026-10-24)

T29 made `spool run status` show `last merged: ticket · short sha · ticket/id` under `no active run in 'project'`. The data comes from the newest finished row in the integration journal (`last_integration` → `last_merged` → `Current.last_merged`), and `runs/current` returns it as `last_merged`. A CLI test after a real merge covers it.

## Chore · Cut tokens per ticket

- The token budget counts weighted tokens (cache reads at a tenth), with `cache_read_tokens` stored per attempt (schema 4) and the weighted total in `spool runs list|show`; the implementer prompt asks for fewer, larger turns; the prompt keeps the newest 3 `PROGRESS.md` entries and 20 `DECISIONS.md` lines (`context.progress_entries`, `context.decisions_lines`); the implementer's env sets `npm_config_verify_deps_before_run=false`; DECISIONS 202–205.
- Real run (the T13 hello ticket): 1 attempt, 6 model calls, 60,551 in (49,447 cache reads) and 1,848 out, 17,896 weighted. Before (T13): 47,383 in and 1,627 out, cache reads and calls not recorded.

## Chore · Real Codex check

- Checked against real Codex CLI 0.166.0 (ChatGPT login, Fedora, bubblewrap 0.12.0). The opt-in real test passes (one turn, 15,036 weighted tokens, ~6 s); a scratch ticket merged with Codex as implementer and Claude Code as reviewer (one attempt, gates passed, approved).
- Fixes: Codex's own install under `~/.codex/packages` stays runnable while the rest of `~/.codex` is denied (`denials_except`), and read-only profiles can read it; `--strict-config`; browser, computer use, remote plugins and other default-on features off; network failures count as denials. A Codex reviewer or planner gets a read-only shell warning in `spool agents` and at run start.
- Found, documented: filesystem denials don't appear in Codex's `--json` (enforced, not logged); `files_changed` is best effort; the token budget applies only after Codex's single turn; Codex may write anywhere in `/tmp`.
- `task.md`: OpenAI terms for a ChatGPT login driven by a third-party tool is a v0.1.0 release blocker (DECISIONS 272 stays unclear). DECISIONS 273–274; a redacted real stream in `tests/fixtures/agents/codex/recorded/`.

## Chore · Codex worktree guard and known limits

- `CodexCliRunner.run()` refuses a worktree inside `/tmp`, `/var/tmp`, `$TMPDIR` or `tempfile.gettempdir()` (symlinks resolved) before anything starts; `spool agents` shows a `worktrees` line for `worktrees_dir`. Tests opt out with the `allow_temp_worktree` constructor argument, which `make_runner` never sets.
- `docs/agents.md` "Codex: known limits": unreported filesystem denials, the token budget acting only after the turn, the npm install unchecked. DECISIONS 275.

## Chore · Docs split

- `DECISIONS.md` is now an index (`NNN · title · area file`); the 329 entries moved word for word into `docs/decisions/<area>.md`: core, projects-tickets, runloop, agents, git-github, api, desktop, codegraph, tracker (empty).
- `PROGRESS.md` starts with a "What exists" summary and keeps the last 5 entries; older ones moved word for word to `docs/progress-archive.md`.
- `CLAUDE.md` holds rules only and says what to read first; the Graphify rebuild steps moved to `docs/codegraph.md`.
- `scripts/check_decisions.py` (in `just lint`): every index number has exactly one entry and the reverse, no gaps or duplicates, titles match the entry headings, each line names the right file. Tests in `daemon/tests/test_layout.py`.
- `task.md`'s example `merge_policy` already used the model's keys (`max_diff_lines`, `protected_paths`; fixed in 7b4f640), so it is unchanged.
- DECISIONS 330.

## Chore · Context pack reads split decisions

- `services/context/decisions.py`: `read_repo_docs(repo, count)` reads `CLAUDE.md`, `PROGRESS.md` and `DECISIONS.md`; a decisions index is expanded to the newest `count` full entries from their area files, in number order. The run loop and `spool prompt show` use it.
- Area paths from the index are read only inside the repo (no absolute, `..`, drive or symlink-out paths); a missing file or entry keeps its index line with one warning.
- A full `DECISIONS.md` renders byte-identical to before (checked against the existing snapshot).
- `task.md`: the example `project.yaml` has the `template` block and a valid `git.remote`; a test validates it against the model.
- DECISIONS 331.

## Chore · Dev fake runner

- Daemon: `SPOOLHQ_DEV_FAKE_RUNNER=<scenario>`, read once by `spool serve`, gives every role a `FakeRunner` whatever `project.yaml` says and logs `Fake runner active: <scenario>`; refused (exit 1, `SPOOLHQ_DEV_FAKE_RUNNER is for development only`) when `sys.frozen` is set or the scenario is unknown. Scenarios `happy`, `gate-retry`, `review-changes`, `blocked`, `plan` in `spoolhq/devtools/scenarios/` (transcripts) and `devtools/fake_runner.py` (name table, reviewer verdict built from the prompt's "Done when" list). `FakeRunner` gained `delay_s` (0.5 s in dev), `cycle` and `render`; a `Write` outside the worktree is now a policy error that blocks the run (was skipped). `GET /api/agents` adds `fake_runner`. TS client regenerated.
- Desktop: Settings → Agents shows "Fake runner (dev): <scenario>" first in amber; Home's top bar an amber **Fake runner** chip with the scenario as its tooltip; an active fake runner counts as a ready backend.
- `just dev-fake scenario=happy` (or `just dev-fake happy`).
- Live: `just dev-fake scenario=happy` on `test` (plan approved first): T01 implemented in about 4 s with its messages, tool calls and results 0.5 s apart, the real `just install/lint/test` gates passed in 11 s, the reviewer approved, merged as `1f3693e` with tag `ticket/T01`.
- Tests: daemon (each scenario end to end through the API with a real pytest test gate: done in 1, done in 2, done after one review retry, blocked after 4 attempts, a 3-ticket draft plan with no problems; a scenario writing outside the worktree blocks; frozen and unknown refused; the warning and agents passed; `/api/agents` reports it; `cycle`, `render`, cancel during the delay), Vitest (Settings line and no blocker, Home chip and its absence).
- Docs: `testing.md` ("Watching a run without a model"), `agents.md`; DECISIONS 372.

## Faster CI

- Baseline (last 5 green runs on main): `check` took 9.0 min on Linux, 13.6 on macOS and 22.8 on Windows on average (about 31 min wall-clock with queueing); the slowest steps were `just test` on Windows (18.4 min, 17 of them pytest), on macOS (10.3) and on Linux (5.6).
- CI: `ci.yml` became `lint.yml` (Linux), `daemon.yml` (3 OS), `frontend.yml` (Linux) and `rust.yml` (3 OS: fmt, Clippy, `cargo test`, debug build), each with a `paths` filter and a per-workflow, per-branch `concurrency` group; uv, pnpm-store and Rust caches; `just` from the pinned `rust-just` wheel through uv instead of a GitHub download; `Swatinem/rust-cache` v2.9.3 added, pinned to its SHA.
- justfile: `install`, `lint` and `test` split into `-daemon`, `-desktop` and `-rust` parts; `lint-daemon` also runs the daemon tests that read `docs/`, `task.md` or the desktop sources; `test-daemon` runs `pytest -n auto` (`pytest-xdist==3.8.0`, 3 green full runs locally, ~43 s each); `just t <path>` runs one daemon or desktop test path quickly.
- `graphify-out/` is no longer tracked (ignored, files kept locally); `CLAUDE.md` lost the rebuild rule and gained "Saving tokens".
- Docs: `architecture.md` ("CI"), `codegraph.md`; DECISIONS 395–398.

## Windows git config race

- Cause (Windows daemon job of run 44615500626, attempt 1): `tests/cli/test_run.py::test_integrate_merges_a_held_ticket` failed with "git show-ref failed (exit 128): warning: unable to access '.git/config': Permission denied". The project load's `default_branch` check (`has_local_branch`, `git show-ref`) read `.git/config` while the resumed run's worktree teardown ran `git branch -D` on the ticket branch, which rewrites the config to drop the branch section and its SpoolHQ marker.
- `services/git/runner.py`: `run_git` holds an in-process lock per repository while git runs, keyed by `git rev-parse --git-common-dir` (cached per path; a repo and its worktrees share one lock; outside a repo the folder is the key). On Windows a call whose stderr shows git couldn't read or lock the config (`could not lock config file`, `unable to access` or `Permission denied` with `config` on the same line) is tried up to 3 times, 100 ms then 300 ms apart, logging "git config busy; retrying git <subcommand>"; any other failure returns at once.
- Tests: two threads on one repo never overlap, two repos do (a barrier), a repo, its worktree and a subfolder share one lock, each config message retried then succeeding, three failures returning the error, other failures and Linux/macOS not retried, a stress test (20 threads, 100 `branch -D` and 100 config/ref reads on one repo) on every OS.
- Docs: DECISIONS 399.

## Copier failure test flake

- Cause: `tests/services/templates/test_generate.py::test_a_copier_failure_is_reported` asserted that `render` left no folder after a Jinja error. `render` passes `cleanup_on_error=False` (the caller cleans up), and Copier walks the template with unsorted `os.scandir`, so whether `README.md` was written before `bad.txt.jinja` failed depended on directory order: never on tmpfs (newest entry first, so it passed locally), always on btrfs (creation order, 5/5 failures), by name hash on ext4 (CI's Ubuntu). No product bug: the creation job records the repo folder before rendering and its rollback removes it (paths it can't delete go in `rollback.left`); `check_template` removes its temp folder in a `finally`.
- Tests: the broken file sits in `sub/`, which Copier always creates first (it yields folders before their contents), and the test asserts the partial output is left to the caller; new `test_job.py::test_a_copier_failure_rolls_back` runs a real job on that template and checks the repo folder and workspace are gone with nothing left over (it fails if the repo isn't recorded for rollback).

## Model per role

- Format: `agents.planner|implementer|reviewer` is a backend name as before, or `{backend: <name or default>, model: <name>}`; parsed into `RoleSettings` either way and dumped as the plain name when it has no model, so existing files stay byte-identical and the settings route writes a mapping only for roles with a model. A run's model: the role's, else the backend's, else the backend's own default (`Agents.model_for`); `base_url` stays per backend.
- Validation: model names (role and backend) are 1 to 100 of `A–Z a–z 0–9 . _ : / -`, not starting with `-`; a bad one is 422 with `agents.<role>.model`. They reach each CLI as their own argument, as before.
- `spool agents --project` prints each role's model and its source: `model: claude-opus-x (from role)`, `(from backend)`, or `default`.
- Desktop: the Settings tab has a model field per role ("Leave empty to use the backend's model"); each backend's model and base URL moved under Advanced as "<backend> defaults". An untouched mapping is sent back as the file spelled it.
- Tests: plain role names round-trip byte-identically; mapping round trip; precedence; planner and implementer on Claude Code with their own `--model` each; bad (`-rf`, a space, 101 characters) and good (`claude-sonnet-x.y`, `qwen2.5-coder:7b`) names, through `project.yaml` and the settings route (422 field); the route writing a mapping as only its new lines; `spool agents` sources; Vitest (a model field per role, mappings only for roles with a model, an untouched mapping kept, the role model's 422 on its field, backend defaults under Advanced).
- Docs: `agents.md`, `project-yaml.md`; DECISIONS 425.

## App launch test

- CI first: main's latest runs (T52 fixes) were green; nothing to fix.
- `scripts/smoke_app.py` (standard library only): starts the built app on a temp `SPOOLHQ_HOME`, projects folder and free `SPOOLHQ_PORT`; passes when its daemon answers `GET /api/health` with `service: "spoolhq"` within 60 s and the app is alive 10 s later; fails on an early exit, `panicked` in the output, no health or another service, printing the app's output and the daemon log; then `POST /api/shutdown`, stops the app and fails if a new `*spoolhq*` process is left after 15 s.
- `release.yml`: a "Launch test of the app" step after each OS's bundle checks (the AppImage under `xvfb-run` and `dbus-run-session` with `APPIMAGE_EXTRACT_AND_RUN=1`, the app the silent setup installed, the app in the mounted `.dmg`); `xvfb` added to the Linux packages; a weekly dry run (Monday 06:00 UTC, `schedule`), with `DRY_RUN` true for scheduled runs.
- Local: the pre-fix T50 AppImage fails it with "the app panicked" and the rustls message in the output, leaving no process behind.
- Tests: pytest in `tests/test_layout.py` (clean run; early exit, panic, no health, wrong `service` and leftover processes each fail with a fixed message; the process listing).
- Docs: `packaging.md` (launch test, weekly dry run); DECISIONS 477.

## Free port for the start contract check

- The contract check ran `start` without a port, so fastapi-react's `just start` bound 8000 and failed as "exited after 0.0s" whenever 8000 was taken; T68's two failing daemon tests were that. `check_start` now appends a free ephemeral port, and reports a port taken in between as such, never as a template that exits early (DECISIONS 516).
- Tests: `check_start` passes with another listener on 8000 (red without the fix) and blames a taken port, not the command. The real fastapi-react contract tests pass with 8000 held.
- T68's teardown tests were checked by disabling `killBackend` and `stopBackend` in `smoke.js`: all seven `clean`-fixture cases went red on the leftover uvicorn process, then the script was restored.
- Plan: T68's file now describes the API seed and `.smoke/` screenshot; T67's Gates panel line moved to T39.

## Investigation: Claude Code backend reports "usage limit" (2026-12-03)

Analysis only; no code changed.

- The `claude` CLI (2.1.336) works standalone. It picks up `model: claude-opus-5-5` from `~/.claude/settings.json`.
- SpoolHQ passes `--setting-sources=` and no `--model`, so that setting is dropped and the CLI uses its built-in default, `claude-fable-5-2`. On this subscription that model needs usage credits. The CLI emits `rate_limit_event` `{status: "rejected", errorCode: "credits_required", resetsAt: 2027-01-01T00:00Z}`, a synthetic assistant message with `error: "rate_limit"`, a 429 result ("Fable 5.2 requires usage credits. Switch to another model…") and exit 1.
- `ClaudeStreamParser._outcome` does not match the text against `USAGE_LIMIT_RE` ("usage credits" is not "usage limit"). It falls through to `if self._limit_rejected or self._assistant_rate_limited: return Outcome.USAGE_LIMITED`. The run pauses until the start of the next billing month, then hits the same rejection again. `errorCode` is never read, and the exit code and stderr are dropped for non-`ERROR` outcomes.
- With `model: claude-opus-5-5` set for the backend, the same adapter run completes.
- The T27 contract suite passes because it replays recorded transcripts through a fake `claude`. The opt-in live `test_real_run.py` (`SPOOLHQ_REAL_AGENT=1`) fails with this exact outcome.
- Interface: every flag the adapter sends is in `claude --help` except `--max-turns`, which is no longer listed but is still accepted.

## T69 follow-up · Require anchored criteria or a stated reason

`unanchored_criteria` no longer guesses which tickets need values. A generated ticket is flagged when it has neither a literal in "Done when" nor a non-empty `needs_examples`. Ticket files without the key are exempt, and the evidence inventory's sample data is cached on paths and mtimes. Full note, decisions and measurements: [T69](T69-the-planner-writes-criteria-anchored-to-real-values.md#progress).

## T76 follow-up · Persist and bound the unattended session

The unattended session is stored on its run (schema 13), so a restart resumes it as unattended; budgets are cumulative across resumes; gate names in `run.unattended_allow` fail validation; the summary shows each ticket's real status; hold mode is warned about. Full note and decisions: [T76](T76-unattended-mode.md#progress).

## Flaky tests: give each test its own resources (2026-12-04)

Measured with `just test`'s `-n auto` (CI runs the same `-n auto`), 50 full-suite runs, plus 50 runs of `tests/services/gates` and `tests/services/git` with one CPU burner per core.

- `git/test_runner_lock.py`: 2/50 full, 25/50 loaded (per test up to 8/50). It patched `subprocess.run`, `time.sleep` and `sys.platform` through `runner.*`, which set them for every thread of the xdist worker; a leftover thread then ran `git` the fake way, or the test counted its calls. Whether `runner._git_path` was cached also depended on test order. Now it fakes `runner._spawn`, gives `runner` a private copy of `time`/`sys` (`tests.conftest.patch_module`) and resets `_git_path`. After: 0/50, 0/50 (DECISIONS 546).
- `gates/test_smoke.py::test_check_start_accepts_a_command_that_keeps_running` (found here, fifth): 2/50 loaded. The test helper `alive()` read `/proc/<pid>/status` of a killed orphan that the system reaper collects at any moment, so it saw a zombie as alive or crashed on the vanished entry. Zombies and vanished entries now count as gone. Test code only: gate cleanup never checks liveness. After: 0/50 (DECISIONS 547).
- `gates/test_process.py::test_timeout_stops_the_whole_process_tree`: unreproduced in 100 runs (50 full, 50 loaded). It uses the same `alive()`, so it is probably the same race; not confirmed.
- `gates/test_smoke.py` port 8000 tests: never failed, but every worker shared the real port 8000. They now use an ephemeral listener (DECISIONS 548).
- 29 patches of shared standard-library modules in 13 test files were changed to `patch_module`; `scripts/check_test_patches.py`, run by `just lint`, fails on new ones (DECISIONS 549).

## T81 follow-up · Every adapter names its model (2026-12-05)

Codex and the Agent SDK refuse a run without a model, as Claude Code does; only `credits_required` (a known entitlement code) blocks, and an unknown `errorCode` pauses and is logged; the live Claude test asserts what was denied, not how often. Full note and decisions 555–558: [T81](T81-the-claude-code-backend-sends-an-explicit-model.md#progress).

## SDK timeout bound and `just ci-wait` (2026-12-05)

- `test_contract.py::test_a_timeout` failed on Windows CI for the Agent SDK case at c2f56aa and passed only on a re-run. One second was too short for a slow runner to start the fake CLI and write its file; all four parametrised cases share the budget, now 10 s (`TIMEOUT_S`). `test_claude_cli.py::test_timeout` had the same one-second bound on the same file assertion and gets 10 s too; its stop guard moves from 30 s to 50 s, still under the fake's 60 s sleep. Contract file locally: 35 passed in 42 s (DECISIONS 559).
- `just ci-wait` (`scripts/ci_wait.py`) waits for the current commit's CI runs by ID from the full SHA, prints each run and job with its conclusion, and exits 1 on any failure, 2 on no runs or timeout. Tested with a fake `gh`; run against GitHub on c2f56aa it printed all three workflows and their nine jobs as success and exited 0. Documented in `CONTRIBUTING.md` (DECISIONS 560).

## Model catalog verified live (2026-12-05)

- **Catalog, checked live** through the real `POST /api/projects/{name}/agents/test` route (a scratch test using the app, SpoolHQ home outside `/tmp`, since Codex refuses temp folders). Claude Code 2.1.337, subscription: `claude-opus-5-5`, `claude-sonnet-5-5` and `claude-haiku-5-5` work, and `model_used` matched the request each time. `claude-fable-5-2` was `refused (credits_required)`, so the name exists (an invented `claude-opus-9-9` gives `no_answer`). Codex 0.166.0, ChatGPT login: `gpt-6-luna` and `gpt-5.6-luna` work; `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-6-astra`, `gpt-6.1-sol` and `gpt-6.1-terra` all fail as `no_answer`, like an invented `gpt-9-bogus`; `codex exec` says "not supported when using Codex with a ChatGPT account". Neither `-sol` name is in Codex's own model cache, which lists `gpt-6-luna` and `gpt-5.6-luna`. Removed all five. Agent SDK: not tested, no Anthropic API key here. Provenance per name is now in `models.json` (version `2026.12.05.1`) (DECISIONS 568–569).
- **Debounce**: `useModelSuggestions` fetches once the base URL has settled for 500 ms and aborts a request it leaves behind; the shortcut comment is gone (DECISIONS 570).
- **Test button against real CLIs**: the route the button calls, as above. Claude Code: `{"outcome": "works", "message": "claude-opus-5-5 works", "model_used": "claude-opus-5-5"}`. Codex: `{"outcome": "works", "message": "gpt-6-luna works; codex-cli doesn't say which model it used", "model_used": null}`, which `Outcome` shows in the success colour as that sentence, with no mismatch flag, so it reads as intended rather than broken. Not clicked in the running app window.
- Noted, not done: Codex's ChatGPT-account refusal shows as the generic "codex-cli or its endpoint did not answer with …", which hides the clearer reason; a Codex entitlement match like `ENTITLEMENT_CODES` would fix that.

## Codex lists its own models; its refusal is recognised (2026-12-05)

- **How Codex lists models**: `codex debug models` prints the catalog refreshed for the logged-in account (the same data as `~/.codex/models_cache.json`); `--bundled` prints the binary's own, which on 0.166.0 lists nine visible models against the account's two. `CodexCliRunner.list_models()` keeps the visible slugs; the suggestions service uses it for `codex-cli` without a base URL, marked `live`, cached 30 s on success; on failure the field says "codex-cli did not list its models". Codex was removed from `models.json` (version `2026.12.05.2`); the Claude names and their provenance stay, since Claude Code can't list models (DECISIONS 571).
- **Refusal**: recorded from real Codex 0.166.0 asked for `gpt-6.1-sol` (`tests/fixtures/agents/codex/model_refused.jsonl`); the parser now returns an error naming the model, `model_not_supported` and `agents.backends.codex-cli.model`, and the model test reports `refused` (DECISIONS 572). The app's live-list line names its source (DECISIONS 573).
- **Checked live** through the real routes: `GET …/agents/models?backend=codex-cli` gave `["gpt-6-luna", "gpt-5.6-luna"]`, source `live`; Test with `gpt-6.1-sol` gave `refused`, "codex-cli refused the model gpt-6.1-sol (model_not_supported): this account can't use it"; `gpt-6-luna` still `works`. Not checked with a Codex API-key login.
- Noted, not done: the Agent SDK uses an Anthropic API key, and Anthropic's API has a models route, so its list could be fetched too instead of shipped. `debug models` ignores `--ignore-user-config`, so the user's Codex config can shape the list.

## T70 follow-ups · Acceptance cases are authored at approval (2026-12-05)

T70's measurement: only 2 of the dogfood plan's 11 tickets could be expressed as cases; the other 9 stopped at `awaiting_approval`.

- **Declined, not blocked.** The authoring pass now answers with cases and `declined: [{item, reason}]`; an item in neither is declined as "the authoring pass wrote no case for it". The file is committed even with no cases (`services/gates/cases.py` `CaseFile.declined`), the ticket runs, and its acceptance gate reports `not_checked` listing each declined item and why. Only a backend error, an answer invalid twice, or an invalid file on main still holds the ticket in `awaiting_approval`. The drawer lists declined items (API `acceptance.declined`) (DECISIONS 585, 590).
- **Authored at approval.** `PlanJobs.approve` returns at once and starts a background `plan` run: `author_plan` (`services/runloop/acceptance.py`) writes and commits each approved generated ticket's cases, one phase line per ticket, usage on one attempt; `done`, or `blocked` naming how many failed. The drawer and the per-ticket count read main, so they show the cases from then on. A ticket whose file is still missing at its first run gets it written then, as before; the local `spool plan approve` starts no agent and relies on that. SpoolHQ's file ends its header with `# spoolhq-sha256: <hash of the rest>`; re-approving replaces only a file that still matches, so a user-edited file is kept. Approval's pass and a starting run share a per-ticket lock and re-check the file under it (DECISIONS 586–588).
- **Multi-step HTTP.** An `http` case may list up to 10 `before` requests; each must not fail (status below 400) and the expectations apply to the last. `{{stepN.id}}`, the `id` of step N's JSON response, may appear in a later path (URL-quoted), body or `json`, and must name an earlier step (checked at parse). No other variable, no conditions, no third kind; old one-request files are unchanged. The prompt describes both and shows a declined item (DECISIONS 589).
- **T70 note corrected**: 8d4dfb6's CI failed on Windows and macOS; the green run on every OS is ba4ad71's (Daemon tests 47555636335).
- **Tests**: `tests/services/runloop/test_acceptance_approval.py` (background commit at approval, a failed pass left for the run, an edited file kept and an unedited one replaced, a run waiting on the lock), declined items through whole runs, answer checking, case parsing and the hash, and the runner against a stateful fake app (`POST /api/things`, then `GET /api/things/{{step1.id}}`), a failing earlier step, and a missing id.
- Not measured: the dogfood plan was not re-run against a real backend, so how many of the 9 now get cases (T07 with `before`) or are declined is not known. Not done: the approval pass doesn't show in the drawer while it runs (only in the plan run's phases); a ticket with some cases doesn't list its declined items in the gate excerpt, only in the drawer.

## Declined items reach the gate output; the CLI's approval writes cases; dogfood re-measured (2026-12-05)

- **Measurement, after b41f021.** The authoring pass re-run read-only on T70's plan: the T69 measurement's 11 generated sim-dashboard tickets, repo at `Add input data` (c8cbabb), codex-cli with `gpt-6-luna`, `start: just start` added to a scratch copy of `project.yaml`, `author_cases` called once per ticket. Nothing was tuned. **0 of 11 tickets get a case; all 11 are fully declined** (T70 had 2 of 11). No pass failed. Each ticket's non-test item was declined. The reasons, shortened:
  - T01 (2 items declined): sample import and CSV headers are persistence, with no HTTP or CLI interface; table create and drop are covered by migration tests.
  - T02: no endpoint or command exposes the parsing result.
  - T03: no sync command, startup trigger or route to invoke it.
  - T04: threshold and ceiling are given, but no revision path or field names, and no revision route in the repo. In T70 the pass made up `/api/projects/Bracket/revisions/rev1` here.
  - T05: the repo has only `/api/items` and `/api/health`, and the ticket names no response fields.
  - T06: status values are given, but no request or command shows them. T70 got 3 cases here.
  - T07: no update endpoint or payload shape is defined, so `before` steps had nothing to call.
  - T08, T09, T10: browser-only UI text, labels and a table.
  - T11: documentation.

  The pass now declines whatever the ticket and the repo don't name, where in T70 it invented an interface. The follow-up T70 already named is still open: the planner has to name the path, command or field in each criterion. This is one run per ticket on a non-deterministic backend.
- **`spool plan approve` writes cases.** It used to approve and stop. Now it runs the same selection (`cases_to_write`) and `author_plan` as the daemon's approval, in the foreground. It prints one line per ticket, then the summary that the daemon's plan run uses as its reason (`PlanCases.summary`). It can't open a `RunRegistry` outside the daemon, because recovery would interrupt the daemon's runs, so it records no `plan` run (DECISIONS 591).
- **Partly checked tickets say so.** With cases and declined items, the acceptance gate's command reads `acceptance cases, N Done when items not checked`, and its excerpt ends with one `not checked: Done when item N: <reason>` line per declined item, whether it passed or failed. The Run tab's row and `spool gates` show the command, and a passed row now has output to open. The status stays `passed` or `failed` (DECISIONS 592).
- **Tests**: `test_acceptance.py` (a partial pass and a partial failure), `test_acceptance_run.py` (the declined item shows in a whole run's gate row), `test_acceptance_approval.py` (the CLI's approval commits the same file).
- Not done: `spool plan approve` has no Ctrl-C handling beyond Python's default, and its pass doesn't share the daemon's per-ticket lock, so a ticket the daemon starts at the same moment can be authored twice (the later SpoolHQ file wins).

## Acceptance cases stop assuming unfixed data (2026-12-06)

T83's four follow-ups, plus line endings.

- **No unfixed ids.** `check_answer` refuses a number-only path segment or query value, or an integer `id`/`*_id` in a body or `json`, unless the ticket's text contains that number; the prompt says to take it from a `before` step with `{{stepN.id}}` or decline (DECISIONS 597).
- **Step references, quoted or not.** `gates.load_yaml` reads `{{stepN.id}}` the same either way, for answers and committed files; the prompt asks for quotes (598).
- **Declared commands are cases.** Each `## Interface` line's first backtick span, cut before `→` or the first placeholder, is allowed in a command case, by the pass and by the gate; routes, prose and one-word spans are not (`criteria.interface_commands`, 599).
- **Sample identifiers.** The pass's evidence starts with the sample-data folder and file names (`rev1`, `Bracket`) (`evidence.sample_identifiers`, 600).
- **CRLF.** `Ticket.text` is the body with `\n` endings; the checklist, interface checks, prompts, PR body and `spool tickets show` parse it, and `body` is still saved byte for byte (601).
- **Measured** on T83's plan (same workspace, codex-cli `gpt-6-luna`, `start: just start` in memory, `author_cases` once per ticket, nothing tuned): **2 of 10 get cases**, T03 and T04; no pass failed. T03: one command case on its declared `import-inputs`, `stdout: "9 imported"`. T04: two cases reaching a revision through `before` steps on `GET /api/projects` and `GET /api/projects/{{step1.id}}/revisions`. T05 now declines both items (no route gives revision ids) instead of assuming `1` and `2`. T06 still declines: no route gives a project id. T01, T02, T07–T10 decline as before.
- **Open, not done:** T04's cases can't pass as written. Both `before` steps return lists, and `{{stepN.id}}` reads only an object's top-level `id`, so the case fails on correct work. Its item-1 `json` also lists 6 samples, taken from the evidence's first-and-last-3 excerpt, where the ticket says 15, and lists must match exactly. Two possible checks: refuse a `{{stepN.id}}` whose step's declared route returns `[…]`, and stop giving the pass elided lists to copy. T03's `stdout` assumes wording the interface doesn't fix.
- **Tests**: `tests/services/planner/test_case_rules.py`, `test_cases.py` (unquoted reference), `test_acceptance_run.py` (a declared command runs in a whole run's gate).

## A declared command case must match exactly (2026-12-06)

Security fix for 599, plus the T04 follow-ups the last measurement left open.

- **No prefix matching.** `criteria.interface_commands` now returns `DeclaredCommands`: `exact`, each declaration without a placeholder split once with `shlex.split`, and `unusable`, each declaration with a placeholder (`<x>`, `{x}`, `[x]`, `…`) or an unbalanced quote, with why. `gates.command_refusal` takes them as `exact` and allows a case only when its `argv` equals one token for token; the implementer's own commands keep their prefix rule (582). The pass, the prompt and the gate all use it. A case that tries a placeholder declaration declines its item saying the interface must name the exact command (602, superseding 599).
- **No id from a list.** `criteria.list_routes` reads routes declared `→ [...]`; a case whose `{{stepN.id}}` reads such a step is dropped and its item declined with that reason (603).
- **No whole list from an excerpt.** The prompt says evidence lists are excerpts; `check_answer` refuses an expected `json` list over three items unless the ticket states its length (604).
- **Fixed ids.** A number counts only in a path or right after `id` (`criteria.fixed_ids`, 605).
- **Existing case files**: none are committed, in this repo, the dogfood project or its repository, so none stop being accepted. The case format is unchanged.
- **Tests**: `tests/services/planner/test_case_rules.py` (the seven security tests, `uv run <script>` by name, list routes, list lengths, fixed ids), `tests/services/gates/test_acceptance.py` (exact matching in the gate).
- Not done: the implementer's commands are still prefix-matched; a user-configured command that ends at a launcher (`uv run`) would allow any program. A fully specified but harmful declaration is still allowed exactly as written; the user sees it in the plan before approving.

## A real local-model turn needs a tolerant chat template (2026-12-06)

T84 got a Codex turn as far as a local llama.cpp server, which answered HTTP 500, `Jinja Exception: System message must be at the beginning.` Codex sends instructions plus a `developer` message, and the model's bundled template allows one system message, first. Nothing in this repository's code changed.

- **On the developer's machine, not committed:** the template fetched from `/props` (through llama-swap's `/upstream/<model>/props`; the proxy's own `/props` is 404), a patched copy beside the llama-swap config with exactly two changes (the "System message must be at the beginning" raise renders an in-place `<|im_start|>system … <|im_end|>` block; the "No user query found in messages" check is gone), the original kept beside it, and `--chat-template-file` added to that model's `cmd`. llama-swap's `-watch-config` reloaded it.
- **Direct check:** `/v1/chat/completions` with a system message in second place and one declared tool returned 200 with a tool call (4 s).
- **Real SpoolHQ turn:** a throwaway project, the implementer on `codex-cli` through the endpoint, a one-line ticket (write `hello.txt`). Both implementer turns completed and wrote the file correctly; attempt 1 left out the run note, attempt 2 gave it and the gates passed. The run then stopped at the reviewer, which was on `claude-code-cli` with no model set in that project.yaml, so it was refused before it started: a config gap in the test project, not the endpoint. 29 s wall for the whole run. Codex reports `Model metadata for <model> not found` as an `error` item, which is harmless.
- **Docs:** `docs/agents.md`, "A local model needs a tolerant chat template": the error text, and the `/props` → patch → `--chat-template-file` recipe, with no machine-specific detail. Decision 617.
- A local server that needs no key still needs a placeholder; the run refused until one was stored, as documented.

## `just test` out of memory: measured, daemon leg capped (2026-12-06)

`just test` was killed on the developer's laptop. Each leg was measured on its own in a transient systemd unit (cgroup `memory.peak`, the whole process tree, page cache included) wrapped in `/usr/bin/time -v` (the largest single process).

- **Machine:** Intel Core Ultra 9 275HX, 24 cores, 1 thread each; 31.5 GB RAM; 8 GB zram swap, **all 8 GB in use**; at the start 0.4–0.6 GB free and 12.0–12.4 GB available. Chrome held about 9.4 GB RSS (summed over its processes), VS Code 0.8 GB, Open WebUI 0.5 GB.
- **Peaks:** daemon pytest 5.6 GB / 5.1 GB on two runs (largest process 0.57 GB, 70–74 s); desktop vitest 5.2 GB (0.57 GB, 13 s); Rust `cargo test`, warm build, 4.1 GB (1.5 GB, the linker, 5 s). A cold Rust build was not measured.
- **Parallelism:** pytest `-n auto` → 24 workers; vitest 5 defaults to one fork per core less one, 23 here (28 vitest-named processes seen); cargo defaults to 24 build jobs, 24 test threads, 256 codegen units for the incremental test profile. `just test` runs the three legs one after another (recipe dependencies, no `[parallel]`), so they never overlap and no `test-light` recipe was needed.
- **Leaked processes:** none. The daemon, desktop and Rust legs were each run with `KillMode=process`, so a leftover would outlive the unit; nothing started during a run was alive after it, and systemd logged no "remains running". The Windows leak doesn't happen on Linux.
- **Local model:** resident during the daemon leg: the llama-swap model was loaded (1.8 GB RSS, its weights in the GPU's 8 GB), and it unloaded on its 300 s TTL before the later legs.
- **Changed:** `just test-daemon` adds `--maxprocesses 8`: 3.0 GB peak, 82 s, the same 2783 passed / 19 skipped and 96.79% coverage. CI runners have 3–4 cores, so CI's worker count doesn't change. Decision 618.
- **Not changed:** no leg alone needs more than about 5.6 GB, under the 12 GB available, so the kill most likely came from the leg's peak landing on a machine with swap already full and less free than at measurement (browser, model, editor). That is the machine's state, not something to fix here. Vitest (5.2 GB, 13 s) was left at its default; a cold Rust build with 24 jobs is the remaining unmeasured risk.

## Settings Save sent no If-Match after the Run tab loaded (2026-12-06)

The project's Settings tab failed every Save with `Couldn't save: send If-Match with the ETag from your last GET` (HTTP 428, three times in the daemon log, on a project whose Run tab had been opened first). `useRunLimits` cached `GET …/settings`'s bare body under the Settings tab's own key, `["project-settings", project]`, with no `etag`. With `staleTime: Infinity` the Settings tab took that entry as loaded, `etag` was `undefined`, openapi-fetch drops an `undefined` header, and the PUT went out without `If-Match`. Opening Settings first hid it, which is why earlier saves worked.

- **Fix:** run limits have their own key, `queryKeys.runLimits` (`["project-settings", project, "limits"]`). The Settings tab never edits `limits`, so nothing is lost by not sharing.
- **Test:** `entities/run/model/queries.test.tsx`: after `useRunLimits` loads, the Settings tab's entry is still empty. It fails without the fix.

## A format gate decides the format failure class (2026-12-12)

T71 shipped the formatting repair with no format gate: it read the failing lint gate's log for a formatter's message. Checked against what the formatters print (below), that matching was only partly working, and deciding an outcome from another tool's stdout breaks silently when the wording changes, as ruff's already had. This replaces it.

- **Format gate:** runs after install and before lint. `commands.format_check`, a new optional command in `project.yaml` and the template contract, decides by its exit code; with only `format` the gate runs it and fails if `git status` changed, and that run is the attempt's one repair (committed, the formatter not run again); with neither it is `skipped` with the reason. Both go through `exact_command`, now in the gates package. The caller passes `status_entries` so the gates package still calls no git itself. Decisions 627–629.
- **Classification:** the lint-log search is deleted with no fallback. New classes `install`, `smoke` and `merge_conflict`; a conflict retry that leaves conflicts is now recorded as `merge_conflict` with the files, so it has a fingerprint. The Run tab labels the three.
- **Old matcher, checked:** run for real, Prettier 3 (`Code style issues found in the above file. Run Prettier with --write to fix.`) and rustfmt (`Diff in <file>:1:`) matched. ruff 0.17.1, the version this repository pins, prints `unformatted: File would be reformatted` and `1 file would be reformatted`, which the pattern `would reformat` does not match, so ruff format was classed `lint`; only ruff up to about 0.8 (`Would reformat: <file>`) matched. black (`would reformat <file>`) and Biome (`Formatter would have printed the following content`) match by their documented output; neither is installed here, so they weren't run. Verdict: partly working. The repair fired for Prettier and rustfmt run inside the lint command, not for current ruff format, and never for a formatter with other wording or a lint command that runs no formatter.
- **Real formatter test:** `tests/services/runloop/test_format_gate_real.py` runs `python -m ruff format` (a dev dependency) through the real gate runner, loop and integrator, with and without `format_check`: the misformatted file is formatted, the gates pass, one attempt. ruff ships wheels for all three systems, so it runs, not skips, on Linux, macOS and Windows CI.
- **Templates:** `fastapi-react`, the only built-in template, declares no `format`, so none needed `format_check`; `test_contract.py` now fails if a template declares `format` without it. The contract check runs `format_check` after `format` and requires exit 0.
- **Also:** T71's last Done-when box ticked (CI passed on all three systems for `a3da4a3`) and its PROGRESS.md entry added.

## Five small fixes before T72 (2026-12-13)

- **Design sources:** `docs/screens-prompt-v0.md`, `docs/design/v0/` (12 PNGs) and `docs/comparison-report.md` are committed byte for byte, and `CLAUDE.md` has a "UI work" section with the order of precedence. Until now no session could read them.
- **Windows paths in declared commands:** broken. `shlex.split(r".\scripts\fmt.ps1")` gives `['.scriptsfmt.ps1']` on every platform, so the command matched itself and then wasn't found. `split_args` keeps backslashes on Windows; a ticket's `## Interface` commands use it too. A second cause on every platform: a relative program (`./scripts/fmt`) was looked up in the daemon's folder, not the worktree. Matching is unchanged. Two limits stay: Windows can't start a `.ps1` directly (`powershell -File …` works), and the agent policy refuses a backslash in any command the implementer may run, so a run needs forward slashes there. Decision 630.
- **Skipped tests are listed:** `just test-daemon` runs pytest with `-rs --no-fold-skipped`; `-rs` alone gives file and line, not the test's name.
- **`spool gates run` leaves the checkout alone:** with only `format` declared the gate is `skipped` with its reason; the run loop and `format_check` projects behave as before. Decision 631 supersedes 629.
- **`fastapi-react` declares `format` and `format_check`:** `just format` (ruff format, then `prettier --write .`) and `just format-check` (the same with `--check`). On a fresh project both exit 0 and change nothing; a misformatted file on either side fails the check untouched and is restored by `format`. Decision 632.
- **What CI skips** (run 49084529223): 32 tests on Linux, 32 on macOS, 37 on Windows. The real-formatter test (`test_format_gate_real.py`) runs on all three. All of `tests/services/templates/test_fastapi_react.py` is skipped on all three, because the daemon job installs no pnpm, so its new format tests run only locally; the `Template smoke` workflow runs the contract check, which includes `format` and `format_check`, on all three.
- **CI:** `e873587` failed one new Windows test that expected the wrong error text for a bare `.ps1`; the commands it checks ran. Fixed in the follow-up commit.

## Template tests run in CI, and an unexpected skip fails the build (2026-12-17)

- **Template tests:** `test_fastapi_react.py` moved unchanged from `tests/services/templates/` to `tests/templates/`. The Template smoke workflow now runs that whole folder (18 tests, 10 of them moved) on Linux, macOS and Windows; the daemon job ignores the moved file. Local `just test` still runs it where pnpm is installed.
- **Triggers:** the workflow already ran on pushes touching the template, the template service and gates, not only on demand; `templates/**` is added. `test_layout.py` reads the workflow file and fails if a template path or the whole-folder command is dropped.
- **Skip check:** `pytest --expected-skips SECTION` (`tests/skips.py`) compares the run with `tests/expected_skips.toml`. Both jobs pass it; see [testing.md](../testing.md#expected-skips). Decision 633.
- **The list**, seeded from run 49085555571: 10 tests that need a real agent, model or GitHub repository, 8 smoke tests the Template smoke workflow runs, 4 Windows-only and 9 POSIX-only tests. So the daemon job skips 22 on Linux and macOS and 27 on Windows, and the template job none.

## A recent coverage mark, a reset, and an honest retry line (2026-12-17)

A follow-up to [T73](T73-coverage-ratchet-tolerance.md), whose all-time mark let one early ticket at 100% refuse every later one.

- **The window:** the mark is the best of the last `gates.coverage_window` merges (new, default 5). Every merge's `integrate` event now records its coverage; T73's events and the old `coverage.json` total still count. No schema version. Decision 644 supersedes 641.
- **Run 2, replayed on its recorded totals:** four of the nine coverage rejections pass (T02 twice at 99.49, T04 twice at 99.12), as under T73. Of the four tickets merged at 98.84%, T08 and T09 now pass; **T06 and T07 would still be refused**, because T01 and T02 both merged at 100% and are still among the last five. A window of 3 refuses none of them. With one 100 followed only by 98.84s, the first five are refused and the sixth passes. If refused tickets never merge, nothing ages out: that takes a reset.
- **The reset:** `spool coverage reset <project> [--reason] [--yes]`, recorded as a `coverage.reset` event and shown in `spool runs list`, `spool runs show` and the transcript. Agents and gates get `SPOOLHQ_IN_RUN=1`, and the command refuses there and in a worktree. Decision 645.
- **The retry line** no longer says any check will reject tests written for the number. Decision 646 supersedes 643.
- **The message and the Gates panel** say which merges the mark came from: `high-water mark 99.4% (best of the last 5 merges)`.
- [x] CI is green on Linux, macOS and Windows

## A window of three, and a floor in the template (2026-12-17)

- **The window** defaults to 3 (`gates.coverage_window`), not 5. Run 2's recorded totals replayed: no ticket that merged is refused, and the same four rejections pass (T02 twice at 99.49, T04 twice at 99.12); the test also holds five, which refuses T06 and T07. One 100% followed only by 98.84s still refuses the first three and passes the fourth. Decision 647 supersedes 644.
- **The floor:** `spoolhq-template.yaml` takes `coverage_floor`, and `fastapi-react` sets 80. Decision 648. A freshly generated project passes its gates with it.
- **No progress on coverage:** the stop's reason names `spool coverage reset <project>`, and says it doesn't change the floor.
- [x] CI is green on Linux, macOS and Windows

## Every "Done when" item says how it will be checked (2026-12-18)

A follow-up to [T83](T83-the-planner-names-the-interface-each-ticket-creates.md) and T72: the planner wrote items no change could prove, like dogfood run 2's T11 item "DECISIONS.md covers the required assumptions, …", which now blocks at once under T72.

- **Format:** each item ends with `<!-- check: diff -->` or `<!-- check: gate:<name> -->`; the tickets store reads it into `DoneItem.check` and strips it from the text. Frontmatter is untouched, so files round-trip byte for byte. Decision 649.
- **Planner:** `done_when` items are `{text, check}` objects; the prompt has a new section with what never qualifies and one rewrite, and lists the project's declared gates (`checks.declared_gates`). Decisions 650, 654.
- **Validation** (`services/planner/checks.py`): no check, any value but the two, a gate the project doesn't declare (the message lists the real ones), or text naming `PROGRESS.md`, `DECISIONS.md`, `docs/decisions/`, the run note or the agent's report. The backstop is that fixed list; "records the reviewer's decision" passes. A failing plan is re-asked once with the items; a second answer wrong only in checks is written and each item blocks approval as `invalid_check`. Decisions 651, 652.
- **Old plans:** unmarked items are read as `diff`, never blocked or rewritten, and reported once as `unvalidated_checks` (banner, `spool plan show`/`generate`). Decision 653.
- **Reviewer:** `gate:<name>` items reach T72's `gate_checked` through one function, `gates.gate_checked`, used by the run loop and `spool review`. Decision 655.
- **App:** the drawer shows each item's check as icon + label; rejected items are banner problems with reasons and disable Approve plan; unvalidated items are one notice. Decision 656.
- **Re-score:** run 2 (sim-dashboard, 11 tickets, 33 items): 1 rejected, T11 item 2 (DECISIONS.md). sim-dashboard-detailed-local (20 tickets, 97 items): none. Only fakes were used; the real planner was not run.
- **Left out:** tickets drafted from a request (Add ticket) don't ask for checks; their items are unmarked and reported as unvalidated.
- [x] CI is green on Linux, macOS and Windows

## Lock dependencies against the merge base (2026-12-20)

A follow-up to [T97](T97-the-agent-declares-a-dependency-spoolhq-locks-it.md). T12 in sim-dashboard-detailed-local had `react-router-dom` and `@tanstack/react-query` in `package.json` but not in its lockfile, and install failed `ERR_PNPM_OUTDATED_LOCKFILE` on every attempt: the lock check compared each attempt with its own start, and the install stamp hashed lockfiles only, so recovery never ran.

- **Base:** `lock_dependencies` compares the branch with the merge base; approved ones aren't asked again, and current lockfiles make no commit. Decision 682.
- **Stamp:** manifests are hashed too, so a manifest change runs install and its recovery. Decision 683.
- **Missing recipe:** a failing `just lock` whose `just --show lock` also fails blocks, saying the recipe is missing and what to declare; it never asks the agent to check names and versions. Decision 684.
- **Reject:** only the declined dependencies are put back; the hold lists only those not yet approved. Decision 685.
- Verified with fakes and real git (and real `just` for the missing recipe), not against a copy of T12's real branch.

## A named gate proves only the assertions it covers (2026-12-23)

A follow-up to [T100](T100-a-case-proves-the-whole-item-or-the-item-goes-to-the-reviewer.md), which left two ways for a gate's result to stand for a whole item: a command named beside other claims, and a `gate:<name>` marker.

- **`gate_asserts`:** an item's record in the case file maps a gate to the assertions its passing proves, validated like `asserts`. Decision 703.
- **One union** of case `asserts` and `gate_asserts`, inside `gate_checked`; less than full cover is a reviewer item told what each case or gate proved. A gate with no `gate_asserts` proves nothing, so old plans' items of this kind go to the reviewer. Decision 704.
- **"`just test` passes"** alone stays gate-checked with no entry in the file. Decision 705.
- **Declined as well:** accepted, and declined wins. Decision 706.
- **The authoring prompt** says what a passing command proves and that a marker is not proof. Decision 707.
- **Re-score**, every gate taken as passed: 0 items change outcome in either direction: of 130 with the files on main, and of 127 with freshly authored ones. All 33 items that say a command passes say only that; none names one beside another claim, and neither plan has markers. One item (`sim-dashboard-detailed-local` T22 item 1) lists commands a README must name.
- **Real authoring pass** (Codex; `gpt-6.3-astra` and `gpt-6-luna`): the first prompt answered 32 of 33 tickets with no `gate_asserts`, correctly; `sim-dashboard` T01 was refused for an item both declined and cased or gated. The final prompt reached only 6 tickets before Codex's usage limit, also with none.
- **Probe:** since the plans hold no such item, an in-memory ticket with seven was authored too. First prompt: `gpt-6.3-astra` 0 false of 20 claims in 4 answers; `gpt-6-luna` 2 false of 3 in 2 answers (items marked `gate:test`), and 2 answers invalid. Final prompt: one `gpt-6-luna` answer, 0 false of 1; the other 7 hit the limit, so the wording's effect is barely measured.
- **CI:** `289a3eb` failed one unrelated Windows test, `test_a_run_merges_while_clickup_hangs`: the run took 23.9 s against a 15 s wall-clock limit. The test now asserts that the tracker call is still hanging when the run ends, instead of a time.
- [ ] CI is green on Linux, macOS and Windows

## Auto-merge after a resolver fix, and whole items everywhere (2026-12-23)

A follow-up to [T95](T95-the-automatic-block-resolver.md).

- **The flag.** `resolver_touched` in `run.unattended_allow` waives that one rule in unattended mode, so the ticket merges and its dependents run. Off by default, and ignored when unattended mode is off. Decision 720.
- **What still stops such a ticket:** `protected_paths`, `new_dependencies`, `needs_human` and `unanchored_criteria` unless allowed themselves, `hold_mode` always, a failed gate or guard, and a rejected review.
- **Settings.** A toggle beside the resolver's own, without the confirm the other waivers ask for; disabled, with the reason, while unattended mode or the resolver is off.
- **Summary.** A ticket merged this way says what was changed and which command prints both texts. Decision 721.
- **Whole items.** `parse_done_when` returns every line an item spans. Readers that saw only the first: the reviewer's and the case-writing step's lists, gate matching, the test guard's hint, the planner's checks (`unanchored_criteria`, item checks, the test-command item), the pull request text, `spool tickets show`, `spool review`, the drawer's own parser (removed) and the fake reviewer. Decision 718.
- **`spool review`** uses `as_judged`, like the run loop. Decision 719. Its diff still shows the resolver's commit to the case file, which the run loop leaves out.
- **Squash warning** at the top of a pull request that holds a resolver commit. Decision 722.
- Everything here was tested with fakes: no real resolver, planner, reviewer or GitHub was used.

## Linux CI on every push, macOS and Windows every night (2026-12-24)

- **Workflows:** `daemon.yml`, `rust.yml`, `package.yml` and `template.yml` choose their systems from the event and can be called; their concurrency groups no longer use `github.workflow`. The new `other-systems.yml` calls them for macOS and Windows at 02:17 UTC when `main` has changed, and by hand. Pull requests and `v*` tags still run on all three. Decision 751.
- **`just ci-wait`** waits only for the push's runs and adds one line on the last finished "Other systems" run. **`just ci-others`** starts that workflow on the pushed `main` and waits for it. Decision 752.
- **Rules:** a ticket is done when CI is green on Linux (`CLAUDE.md`, `CONTRIBUTING.md`); T74, T119 and T26 say so in their "Done when" lists.

## SpoolHQ's own lockfile commit is never out of scope (2026-12-25)

- **Cause.** A ticket added packages and its scope said not to edit the lockfile. SpoolHQ's lock step committed `pnpm-lock.yaml`, the reviewer reported it as out of scope twice, and the ticket blocked as no progress with every item met.
- **Fix.** `spoolhq_lockfiles` (`runloop/reviewing.py`) finds the lockfiles only SpoolHQ committed, by the hashes in the ticket's lock records, and passes them as `ReviewInputs.spoolhq_files`. `check_review` drops scope findings and product problems on them into `ignored`, and the prompt tells the reviewer to judge the manifest. Decision 771.
- **At the source.** The planner's and the ticket draft's prompts say not to write rules about lockfiles.
- **Left as it is.** An attempt whose own commit touched a lockfile keeps the finding counting for the rest of the branch, even after SpoolHQ put it back. `spool review` doesn't work the files out.
- Tested with fakes and real git; no real reviewer was run.

## `ci-wait` survives a failed `gh` call; `project.yaml` is named once (2026-12-25)

- **`scripts/ci_wait.py`:** one failed `gh run list` or `gh run view` ended the wait with a traceback that hid gh's reason. A failed poll is now repeated at the next one, and five in a row end the wait with exit code 2 and gh's own text. Every other failed call ends the same way at once; `gh workflow run` is never repeated, since it would start a second run.
- **`project.yaml: project.yaml: …`:** for a problem with the whole file, such as a YAML syntax error, the daemon's `settings_error.message` kept the prefix the app adds. It no longer does, as for a problem with one field. The Settings tab had the same doubling and now says "Couldn't load the settings: project.yaml: …".
- **Found by CI on the way (T122):** a run started at the very moment its project was deleted got a 500, since the run log could no longer be opened. The API now answers 409 whenever a run log can't be opened.
- **T122 on Windows:** a worktrees folder that is itself a link, or a junction, is now kept and listed as left on every system; `rmdir` removed the link on Windows. The app's view of a `UI.md` with Windows line endings no longer has `\r` in its texts. Three tests compared line endings, and one couldn't delete git's read-only files.

## Sessions don't wait for CI (2026-12-25)

- **Rule:** a ticket is done when `just lint` and `just test` pass locally and it is pushed. A session starts with `just ci-last` and fixes a red `main` first, in its own commit (`CLAUDE.md`, `CONTRIBUTING.md`). Decision 780.
- **`just ci-last`** (`scripts/ci_wait.py --last`) prints the last finished push run of each workflow on `main` and the "Other systems" line, and never waits. `ci-wait` and `ci-others` are unchanged.

## Reviews build on each other (2026-12-25)

- **Cause.** Two tickets blocked with every item met and every gate passed. In one, a review rejected as out of scope the change an earlier review had asked for, and the next one reported the undone problem again. In the other, two different duplicates between the same two files counted as "failed the same way".
- **Memory.** `rejections` and `asked_before` (`runloop/product.py`) read what earlier reviews of the ticket sent back from their `review.json` files. The reviewer gets it as `ReviewInputs.asked_before`, the implementer under "Asked by earlier reviews". `check_review` drops a scope finding on either file of such a problem. Decision 781.
- **All at once.** The reviewer is told to report every product problem in one review.
- **No progress.** A rejection with a product problem to fix never ends the ticket early; the review retries do. Decision 782, which changes 750.
- **Resolver.** When only product problems and scope findings are open, it may write a note on how to solve them together. Decision 783.
- **Left as it is.** A finding on a new file that a fix creates still counts in code; only the prompt speaks for it. A ticket the resolver touched still waits for a person unless `resolver_touched` is allowed.
- Tested with fakes; no real reviewer was run.

## Only product problems that matter send a ticket back (2026-12-25)

- **Cause.** A ticket took nine attempts and about five million tokens although every item was met and every gate passed from the first: each review found one more product problem, most of them smaller each time, and any problem went back.
- **Weight.** The reviewer labels a product problem `main` or `edge` and says in `when` what someone does to run into it. `ProductProblem.sent_back` is the one rule: `main` and not left for another ticket. No label counts as `main`; `contradicts` always does. Decision 796.
- **Follow-ups.** `follow_ups` (`runloop/product.py`) reads the `edge` problems from the approved review of each merged ticket. They are in `GET …/follow-ups`, `spool run follow-ups`, the review panel, the ticket drawer, a collapsed section of the Tickets tab, and counted in the summary of an unattended run. Decision 797.
- **Block message.** A block at attempt 9 quoted the resolver's answer to attempt 3. It now names only what the resolver did since a person last acted, and says when the resolver wasn't asked because its turns are used up. Decision 795.
- **Left as it is.** An attended run has no summary at its end, so it doesn't count follow-ups there. They can't be dismissed or turned into tickets.
- Tested with fakes; no real reviewer was run, so how well one labels problems is not known yet.

## A paused or interrupted run can be resumed after a restart (2026-12-25)

- **Cause.** A run paused by a usage limit became `interrupted` when SpoolHQ was closed, and its timer was gone. Home's Resume then started the ticket instead of resuming the run (`T22 is running, not ready`), and the project view knew no interrupted run.
- **Paused stays paused.** `runloop/restore.py` takes each paused run back at startup and schedules its timer again. Startup worktree recovery keeps its worktree, and quitting the app no longer cancels it. Decisions 798 and 800.
- **Resume by id.** `run/resume?run_id=` continues exactly that run; starting its ticket says to resume or discard it. Decision 799.
- **App.** "Interrupted T22" with Resume and Discard in the header and the Run tab, from one feature shared with Home. Decision 801.
- **Left as it is.** The app looks only at a project's latest run. An older interrupted run behind a newer one doesn't show there; `spool run resume <project> --run <id>` or `spool run discard <project> <ticket>` ends it.
- Tested with the fake runner across real daemon lifespans; no real model was run.

## macOS and Windows are green again (2026-12-26)

- **Linux.** Four new T109 tests skipped without being expected skips.
- **Windows, tests only.** Four tests compared `\n` with the `\r\n` that `write_text` and git wrote; one test id was 100,000 characters long, over the limit of an environment variable. Three tests that need POSIX permissions and one that needs a named pipe are now expected skips; three symlink tests that were skipped on Windows run there.
- **Time.** The Windows job ran into its limit of 30 minutes and hid these failures. Fewer git starts, git without its launcher and a faster coverage core; macOS no longer waits for a name lookup. The limit is 45 minutes. Decision 860.
- **Claude Code sessions.** The suite passes in one: a fixture clears the `CLAUDE*` and `ANTHROPIC_*` variables.
- No product bug was found; the two product changes only ask git less often.

## The next 14 tickets are filed (2026-12-30)

- **Design page:** [Open project, Add feature, Report bug, and the plan in the repository](../design/open-project-and-the-plan-in-the-repository.md), built by T136 to T147.
- **Tickets:** T136 to T139 put the plan into the repository, T140 to T147 add the new ways in, T148 shows the reviewer the pages, and T149 collects small improvements and leftover faults. Each ticket's full instructions come later, one at a time, because each changes the code that the next one reads.
- **Dependencies:** T53 now also depends on T135 and T148; T26 also on T74, T144, T146, T147 and T149.
- **`Plan.md`:** 144 tickets, about 399 hours, a critical path of 110 h computed from the table, and the order of work below it.
- Documentation only: no code changed, and no decision was recorded, since each ticket writes its own.

## The Windows night of 2026-12-30

- **Result.** "Other systems" run 52721597521 tested `3d84824` (T134). macOS, Rust, the templates and the packages passed. The Windows daemon tests had 5 failures and 6 errors among 5,142 tests.
- **Errors, tests only.** Three cases of `test_a_line_of_a_megabyte_is_read_at_once` had ids of a megabyte. pytest puts the id into an environment variable, which holds at most 32,767 characters there. Fixed in `948f7bd`.
- **Failures.** Git for Windows hides a worktree's `.git`, and Windows refuses to open a hidden file for writing. Four tests stopped at that; the fifth found its run paused with an internal error instead of blocked. Fixed in `5738a2a`; `df5f1d3` also fixes a real fault next to it, a `.git` with junk in it that paused a run.
- All of these fixes are newer than the tested commit. The next night shows whether Windows is green with them.

## The first green night, and skips that failed CI (2026-12-31)

- **Result.** "Other systems" run 52811914490 tested `e927a0c` on 2026-12-30: macOS and Windows are green, daemon tests, Rust, templates and packages. The fixes named above hold.
- **Red push run.** "Daemon tests" failed at `c9abe2a` although all 5,602 tests passed: eight cases in `test_approval_commit.py` (T137) skipped themselves when a case needs, or can't have, a remote, and CI fails on a skip that isn't listed. The earlier runs were cancelled, so it showed late. Those cases are no longer generated.

## The night of T157 on macOS and Windows (2026-12-31)

- **Result.** "Other systems" run 52911770537 tested `c9abe2a`, the first one with T150 to T157. Rust, templates and packages are green. The daemon tests had 2 failures on macOS and 21 on Windows, next to the skips that `8beee64` already fixed. All were in the tests; no product fault was found.
- **CRLF, 19 on Windows.** `move_into_repo` looked for `\nstatus: ready\n` in tickets that Windows writes with `\r\n`, so no ticket moved and there was "nothing to run". Writing them with `\r\n` on Linux gives the same 19 failures, and none with the fix.
- **`.SPOOLHQ/`, 2 on macOS and 1 more on Windows.** Where the disk doesn't tell upper and lower case apart, git lists the agent's file in both spellings. SpoolHQ refuses both; the test expected one. Reproduced and checked on a case-insensitive tmpfs.
- **A line break in a name, 1 on Windows.** Git for Windows refuses such a name in the index, so the test now turns `core.protectNTFS` off for that one command. That can only be seen on Windows, in the next night.

## The night of T160 on macOS and Windows (2026-12-31)

- **Result.** "Other systems" run 52927944167 tested `c2fee24` (T160): macOS and Windows are green, daemon tests, Rust, templates and packages. The fixes after `c9abe2a` hold, also the one that only Windows could show. T158 is newer and not in it.

## Left over from T158 (2026-12-31)

- A package download that fails in an outage counts as a failed install or gate.
- The block resolver doesn't know an outage.

## The night of T140 on macOS and Windows (2026-12-31)

- **Result.** "Other systems" run 52940574396 tested `09213b1` (T140, with T158). Windows, Rust, templates and packages are green. The daemon tests had 5 failures on macOS among 5,850, in `test_confirm_and_open.py` and `test_move_plan.py`. No product fault was found.
- **Cause, tests only.** Since `4d03d52` the tests' `SPOOLHQ_PORT` was one that a socket held without listening. Linux and Windows refuse such a connection; macOS drops it, so every call of the CLI waited for its 5 s timeout and said "did not respond" instead of "not running". The port is now 1, which nothing uses and every system refuses. Only macOS can show that, in the next night.

## The night of T141 on macOS and Windows (2027-01-01)

- **Result.** "Other systems" run 53122059727 tested `e7851a7` (T141, with T160, T162 and T163): macOS and Windows are green, daemon tests, Rust, templates and packages. The port fix after T140 holds, which only macOS could show.

## The night of T145's plan on macOS and Windows (2027-01-01)

- **Result.** "Other systems" run 53191474689 tested `b4312df` (with T167, T169 and T171). macOS, Rust, templates and packages are green. The Windows daemon tests had 2 failures among 6,513, and 2 skips that no list names. All four are in the tests; no product fault was found.
- **Read-only files.** `test_a_fresh_clone_plans_like_the_first_machine` deleted a repository with `shutil.rmtree`, which stops at git's read-only files there. It now uses `remove_path`, as SpoolHQ does.
- **An open file.** `test_a_link_is_not_followed[.spoolhq]` renamed the folder that holds the run log, which Windows refuses while the log is open. The test closes it first. The cause is inferred from the message, not seen on Windows.
- **Skips.** `test_a_link_is_no_manifest` now skips only where no link can be made. `test_text_of_the_repository_is_data` needs a file name that Windows doesn't allow, and is in the list.
- Only Windows can confirm these, in the next night.

## The night of T173 on macOS and Windows, and a leftover of T175 (2027-01-02)

- **Result.** "Other systems" run 53253361906 tested `3f1433b`. The daemon tests had two failures on Windows and two on macOS. One is a fault in SpoolHQ, three are in the tests.
- **A leftover child, Windows, SpoolHQ's fault.** A test that leaves a process kept the bug proof's folder locked, since `taskkill /T` misses a child whose parent already exited. Gate commands now run in a Job Object there, which is stopped after a normal exit too (decision 1091). The removal of a temporary worktree is tried again for at most 5 seconds on Windows.
- **Codex's line about worktrees, macOS.** Since `375d2db` the tests' temporary folder isn't above `tmp_path`, so the test passed only under `/tmp`. It now sets `TMPDIR`. Reproduced on Linux with `--basetemp` under `~/.cache`.
- **Links, Windows.** With `core.symlinks=false` git keeps the mode of a link for the file that replaces it. The test takes the links out of the index first. Reproduced on Linux with that setting.
- **`maintenance.lock`, macOS.** The lock of git's background maintenance vanished while the test copied the repository. The copy leaves it out.
- **Creating a project, left over from T175.** A creation job whose thread couldn't start stayed "running", so its name was taken until a restart. The job is now removed and the error raised again.
- Only Windows can confirm the Job Object and the released folder, and only macOS the lock.

## Long text in the Run tab (2027-01-02)

- **Body, cause.** The transcript's `<section>` in `RunLayout.tsx` had no `min-w-0`, so as a flex item it was never narrower than its longest unbroken line: at 1100 pixels, a command of 1,900 characters made it 1,235% of its parent, and the details panel ended 12,700 pixels outside the window. `truncate` in the rows had nothing to cut against. Both panels now have `min-w-0`, and text without spaces wraps through one inherited `break-words` on the layout.
- **Header, cause.** The title could not shrink, and the steps' box had `flex-1`, a basis of 0, so the header never wrapped and the steps took what was left: six lines at 1440 pixels with a title of 120 characters. The header now has two groups that wrap as a whole: ticket, title, attempt and backend; then steps or result, time and usage. The title is cut with "…" and has a tooltip. The connector follows its step, so no line starts with one.
- **The same fault nearby, fixed:** the lists of failed, interrupted and denied commands, warnings and the lock line in the header, the result panel's reason, notes, denied commands, long tool names, the running gate's command, load errors.
- **Measured** in headless Chromium with a scratch daemon and the fake runner, its transcripts replaced by long ones: a live run and a past attempt at 1100 × 700, 1440 × 900 and 1920 × 1200, light and dark, rows opened and closed, all three tabs. Resolver changes, failed commands, running gates and a blocked run were put into the daemon's answers on the way to the page. All 180 measurements failed before; none do now. No test in the repository covers the widths, since jsdom has no layout.
- **Left alone.** A Bash row shows raw JSON when its input is over 2,000 characters: the daemon's `summarize` cuts the JSON there (`SUMMARY_LIMIT` in `claude_stream.py`), so `toolTarget` can't parse it and shows the first 200 characters as they are.

## Job threads on Windows, and a shorter set there (2027-01-02)

- **Result.** "Other systems" runs 53260051570 and 53277438726 were red on Windows only. Both causes are in the tests; no product fault was found.
- **No run log, 4 on Windows.** `no_thread` in `test_job_ends.py` refused every thread. On Windows `subprocess.communicate` reads a program's output with threads, so git failed before the job started its own. It now refuses only threads with a job's name. The four tests also run with a `_communicate` that starts a thread first; with the old `no_thread` those four fail on Linux too.
- **The time limit.** The Windows job took 44 minutes, and the nightly one was stopped at 45. Windows and macOS now run 4 cases of the two long tests in `test_every_call.py` instead of 12, and the limit is 70 minutes (decision 1095).
- Only Windows can confirm the real reading threads and the shorter time.
