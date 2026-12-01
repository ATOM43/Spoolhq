### T13 · Run loop [Done]

The state machine that ties T08 to T12 together. *Depends on: T06, T07, T08, T10, T11, T12 · 3.5 h*

- Worktree → implementer → gates → retry with the errors (up to 3) → reviewer → fix with the review notes (up to 2) → integrate.
- Limits used up, or a needs\_human verdict: the ticket is blocked and its worktree kept for inspection.
- One run at a time per project, enforced by a lock; pause, resume and cancel.
- `orch run next` and `orch run all`, which stops at the first blocked ticket.

Done when:

- [ ] Fake-runner tests for the happy path, a gate retry, a review retry and the blocked path
- [ ] Cancel during a run removes the worktree and puts the ticket back to ready

## Progress

## T13 · Run loop

- `services/runloop/` (new; the one service that imports the others, new import-linter contract that no service imports it): `machine.py` (pick → implement → commit → gates → review → integrate over a `RunContext`; retry counters and the retry prompt's previous attempt read from the attempt rows and files; budget check; agent outcomes), `loop.py` (`RunLoop`: start `next`/`all`, pause, resume after a pause, a usage limit or a crash, cancel, discard, current; one worker thread per active run), `integrator.py` (`Integrator`, `IntegrationResult`, `HoldForIntegration`), `lock.py` (`.spoolhq/run.lock`), `resume.py` (`ResumeTimer`, reset + 60 s, clock-driven), `model.py`.
- `services/runs/`: schema version 2 (`runs.progress_note`, `runs.reset_at`), `set_run_status(…, reset_at=)`, `reopen_run`, `set_progress_note`, event kind `run.phase`, `RunRegistry.open`; `Transaction` moved to `rows.py` to keep `log.py` under 500 lines.
- `core/daemon_lock.py`: `acquire_lock(path)` / `LockHeld`, shared by the daemon lock and the run lock.
- `services/agents/`: `permission_modes(env, argv)`: init mode `default` only with `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` in the child environment and `--permission-prompts none`.
- API: `api/routers/runs.py` and `api/schemas/runs.py` (start, pause, resume, cancel, discard, current; token required; 404/409 with `detail`); the lifespan builds the `RunLoop` with the installed Claude Code for both roles and closes it on shutdown. CLI: `spool run next|all|pause|resume|cancel|discard|status` (`cli/run.py`), following a run once a second; `ApiClient.post`, error `detail` shown.
- Docs: new `docs/run-loop.md`; `docs/runs.md` (schema 2, `run.phase`, `reopen_run`), `docs/architecture.md`, `docs/agents.md`, `docs/testing.md`, the other service pages' T13 references, README commands, `CLAUDE.md`'s service list, DECISIONS 154–176.
- Tests: `tests/services/runloop/` (happy path with the phase order and the commit on the run branch, gate retry and review retry prompts, every blocked path, cancel, pause and resume, usage-limit pause and automatic resume without using a retry, reviewer usage limit, crash resume and discard, missing worktree, the lock after done, blocked, cancel and an exception, budget, reviewer changing the worktree, hold for integration, `run all` in order and stopping at a blocked ticket, refusals, the resume timer), `tests/api/test_runs.py`, `tests/cli/test_run.py`, run log schema 2 and the permission-mode check.
- Real run (`-m real_agent`, Claude Code, Linux): the scratch ticket (`hello.py` + test) went `done` in 1 attempt (`initial` → approved), 47,383 input and 1,627 output tokens; the reviewer approved. The commit included `__pycache__/*.pyc`, because the scratch repository has no `.gitignore` and `commit_all` stages everything.
