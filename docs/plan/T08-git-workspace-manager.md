### T08 · Git workspace manager

A clean, disposable working copy per attempt. *Depends on: T04 · 2.5 h*

- Refuse to start when the main repo has uncommitted changes, and list the files.
- One worktree per attempt from the latest default branch, on `feat/T04-<slug>`, under `~/.orch/worktrees/<project>/`.
- Every git call as an argument list, never through a shell; ticket text can contain anything.
- Teardown always runs; on startup, worktrees left by a crash are listed and pruned.

Done when:

- [ ] Tests on a temporary repo: create, commit, teardown, and recovery after a simulated crash
- [ ] A ticket title containing quotes and `;` produces a valid branch name

## Progress

## T08 · Git workspace manager

- `services/git/runner.py`: `run_git(args, cwd, timeout=60)` as an argument list with `-c core.quotepath=off -c core.fsmonitor=false`, a non-prompting C-locale environment (`GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0`, repository-location variables removed, empty stdin), `git` resolved once with `shutil.which`; `GitError` with the command, exit code and last 20 stderr lines (`git worktree add failed (exit 128): fatal: …`); `check_git_version()` (2.36 minimum).
- `naming.py`: `slugify` (NFKD, ASCII, lowercase, `-` runs, 40-character cut, `ticket` fallback) and `branch_name` → `feat/<id>-<slug>`, the id checked against the ticket id pattern (moved to `core/ids.py`) and the name against `git check-ref-format --branch`.
- `repo.py` (now on `run_git`): `ensure_clean` (tracked, staged and untracked changes, 20 listed then `… and N more`), `ensure_no_operation_in_progress` (rebase, merge, cherry-pick, revert), `default_branch_sha`.
- `worktrees.py`: `WorktreeManager(repo, project, default_branch, root)` with `create` (checks, stale marked branch recreated, unmarked branch refused, rollback after a failed `worktree add` or marker), `resume`, `commit_all` (`--no-verify`, `user.useConfigOnly`), `teardown` (`worktree remove --force`, read-only-safe `rmtree` fallback, prune, marked branch only, idempotent), `session` with `keep()`, and `list_worktrees` from `git worktree list --porcelain -z` plus unknown folders, with states `ok`, `missing folder`, `not registered`, `no marker`.
- `recovery.py`: `recover_worktrees(manager, keep)` prunes, removes registered and orphan worktrees under the project's root that aren't kept, reports every entry (`pruned`, `removed`, `removed_orphan`, `kept`, `failed`) with path and reason and logs one line each.
- Daemon: the lifespan checks git's version (logs and keeps serving if too old), then recovers worktrees for every workspace after run recovery, keeping tickets whose latest run is `blocked` or `awaiting_approval` (`api/worktrees.py`); a missing repo or failing git is logged and skipped. New `worktrees_dir` setting.
- CLI: `spool worktrees list <project>` (new `cli/worktrees.py`), read-only.
- import-linter: `services.git` may not import any other service package.
- Docs: `docs/git.md`, "Git" in `docs/architecture.md`, README status and commands, a docs index, DECISIONS 71–83.
- Tests: exact slugs and `check-ref-format`, injection titles create no files, quotes and `;` in a title, create/dirty/in-progress/missing branch/stale and unmarked branches/second create/rollback, resume, commit (parent, no-op, failing `pre-commit` hook, verbatim message, missing identity), teardown (idempotent, keep branch, unmarked branch, read-only files with and without git's help), session (exception, keep), listing states, recovery of the six cases and a second pass, a killed subprocess recovered (integration), lifespan with a stale and a blocked worktree and a missing repo, old git at startup, runner errors, the CLI.
