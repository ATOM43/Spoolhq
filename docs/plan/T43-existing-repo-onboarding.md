### T43 · Existing repo onboarding

Make an existing repo quick to set up. *Depends on: T42 · 2.5 h*

- A read-only `POST /api/repos/inspect`: branch, clean state, GitHub origin, commands detected from a justfile, Makefile, `package.json` or `pyproject.toml`, agent settings found, missing notes files.
- The dialog pre-fills the commands, offers the GitHub origin as the remote without filling it in (since T87 and T110), and shows notices for agent settings and Graphify.
- A failing baseline reads "Your tests fail before any change", with the output.
- `PROGRESS.md` and `DECISIONS.md` are created on the first merge only when missing; `CLAUDE.md` is never written.
- A push rejected by branch protection gives a fixed message.
- Ticket ids are never reused (also counting git tags and the run log) and are assigned under a lock shared by the CLI and the daemon.
- The starter spec counts as no spec for Run next.

Done when:

- [ ] Commands are pre-filled for a justfile, an npm and a Python fixture repo
- [ ] A failing baseline is reported as the repo's own failure
- [ ] Ticket numbers are never reused, even across the CLI and the app

## Progress

## T43 · Existing repo onboarding

- Checks: for the existing-repo source, Check commands runs in a detached worktree of `HEAD` at `<worktrees>/<project>/T00` (`run_git`, hooks off), removed afterwards also on failure or cancel; `T00` is never a ticket id, so the T08 startup cleanup removes a crash's leftover. Help line "Runs on your last commit; ignored files like .env aren't included." A failing command reads "Your tests fail before any change: <command>" with its output. Fixes the T42 bug (`__pycache__` in the checkout, first run refused as dirty).
- Daemon: `POST /api/repos/inspect` (`services/creation/inspect.py`, `api/routers/repos.py`): creation's path checks (a dirty repo is reported with its files, not refused), `branch`, `clean`/`dirty`, GitHub `origin`, `commands` with `source` (justfile → Makefile → `package.json` with pnpm/yarn/npm from the lockfile → `pyproject.toml` with `uv.lock`), `agent_settings` (T42's list), `notes_missing`; reads files only (symlinks skipped, 1 MB cap). The first merge creates a missing `DECISIONS.md` (`# Decisions`) next to `PROGRESS.md`; an existing `PROGRESS.md` keeps its bytes; `CLAUDE.md` is never written. A push refused by branch protection (`GH006`/`GH013`) blocks with "main is protected on GitHub; use the Always pull request preset". TS client regenerated.
- Desktop: picking an existing repo calls inspect: detected commands pre-filled with "Detected from <file>", a GitHub origin in More's remote with "Detected from origin", "Clean · on main" or the dirty files with Create disabled, the agent settings info line, the Graphify line when it isn't installed.
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=happy`, a fixture Python repo with a justfile, a GitHub origin, no `.gitignore` and `.claude/settings.json`): inspect gave `just install/lint/test` from `justfile`, the origin, `.claude/settings.json` and both notes missing; creation (without the remote, which would push to a made-up repo) passed all three commands and left `git status --porcelain --ignored` empty with no `__pycache__` or worktree; a hand-added T01 ran next, merged in 1 attempt as `a3d735e` with `ticket/T01`, adding `DECISIONS.md` and `PROGRESS.md`. The desktop window itself wasn't opened.
- Tests: daemon (checkout untouched and the first run done, worktree gone after success, failure and cancel, crash leftover removed at startup; inspect fixtures for justfile, Makefile, npm, pnpm, yarn, uv, none, precedence, symlink, origin GitHub or not, agent settings, dirty, no command run, path refusals, the route; baseline message; notes files created or appended byte-for-byte; branch protection), Vitest (detected commands and source, remote pre-fill, agent settings line, Graphify line, dirty repo keeps Create disabled, checklist help).
- Docs: `api.md` (inspect, the checks worktree), `integration.md`, `github.md`, `architecture.md`; DECISIONS 387–391.

## T43 follow-ups

- Ticket ids: the next id is one more than the highest of the files in `tickets/` (invalid ones included), the repo's `ticket/TNN` tags (`run_git`) and the run log's ticket runs (`services/runs/history.py` `ticket_ids`). The choice and the write hold the in-process edit lock and an OS lock on `<workspace>/.spoolhq/tickets.lock` (`core.daemon_lock.acquire_lock`), waiting at most 10 s, then 409 `ticket_locked` / CLI error "Another SpoolHQ process is adding a ticket; try again". import-linter: `runs` left planner's forbidden list (reached through scheduler).
- Starter spec: the project panel's Run next reason uses the detail's `has_spec` instead of "spec text is blank", so the starter gives "Write a spec first"; a spec save refreshes the project detail.
- Conflict retry: T42's planted-settings check already compares against the main merged in (the integrator sets `base_sha` on a conflict); no code change, now covered by tests.
- Tests: daemon (files to T05 + `ticket/T07` + a T09 run → T10; a held lock → 409 with the fixed message and nothing written, then free; a CLI subprocess and an API create waiting on a held lock get T01 and T02; with the fake runner, settings written while resolving a conflict block with "The agent changed agent settings: .claude/settings.json", settings changed on main before and during the retry don't and the ticket merges — this one fails if `base_sha` isn't moved), Vitest (has_spec false with non-blank starter text → "Write a spec first", a real spec → "Generate a plan first").
- Docs: `ticket-format.md` (Ticket ids), `integration.md` (the retry check); DECISIONS 392–394.
