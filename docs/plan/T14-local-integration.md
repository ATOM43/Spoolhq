### T14 · Local integration

Getting a finished attempt into main safely. *Depends on: T13 · 2.5 h*

- The orchestrator commits, not the agent: `T04: <title>` with a trailer linking the run.
- Rebase onto the current main, rerun the gates, squash-merge, tag `ticket/T04`.
- A rebase conflict goes back to the implementer once, with the conflict; a second conflict blocks the ticket.
- The progress entry is added to `PROGRESS.md` in the same commit.

Done when:

- [ ] Running a 3-ticket fixture project gives 3 commits on main, each with green gates
- [ ] main is never left mid-rebase, even when the daemon is killed during integration
- [ ] **M1:** the orchestrator implements and merges one real ticket in its own repo

## Progress

## T14 · Local integration

- `services/git/integrate.py` (new): `merge_in` (`--no-ff --no-commit`, conflicts left in the worktree), `conflict_files`, `unresolved_files` (unmerged entries and marker lines), `conclude_merge` and `commit` (identity required, hooks off), `start_squash` (detached `HEAD`, soft reset onto main), `unstage`, `stage`, `restore_branch`, `ensure_main_ready`, `advance` (`merge --ff-only` or `update-ref` compare-and-swap), `create_tag`, `tag_exists`, `is_ancestor`, the diff guard (`is_junk`, `is_secret`, `too_large`) and `commit_message`.
- `services/runs/`: schema version 3 with the `integrations` journal; `journal.py` with `start_integration`, `set_integration_state` and `open_integrations`; event kind `integrate`.
- `services/runloop/integration.py` (new): `LocalIntegrator`, which merges main in, reruns the gates when that brought anything, squashes with the `PROGRESS.md` entry, advances main (3 tries), tags and finishes, writing a journal state before each step and taking a test-only `checkpoint` callback. Also `finish`, shared with recovery, and `recover_integrations`. `machine.py`: conflicts start one `conflict_retry`, whose markers are checked before its commit concludes the merge; `gates_failed` after the merge starts a `gate_retry`; integration can be the first step of `drive`. `loop.py`: `LocalIntegrator` by default, `HoldForIntegration` for `run.integration: hold`, `integrate_ticket`, and `resume`'s second half shared as `_continue`. `user_errors` moved to `model.py` to keep `loop.py` under 500 lines.
- `services/context/`: `PreviousAttempt.system_note`, rendered as "Note from SpoolHQ" ahead of "Note from the user".
- `services/projects/`: `run.integration: local | hold`.
- API: `POST /api/projects/{name}/tickets/{id}/integrate`; startup runs `recover_all_integrations` before worktree recovery (`app.state.integration_recovery`). CLI: `spool run integrate <project> <ticket>`.
- Docs: new `docs/integration.md`; `docs/run-loop.md`, `docs/git.md`, `docs/context.md`, `docs/runs.md` (schema 3, `integrate`), `docs/project-yaml.md`, `docs/architecture.md`, `docs/testing.md`, the docs index and the README; DECISIONS 177–194.
- Tests: `tests/services/git/test_integrate.py` (message, guard lists, merge-in, markers, squash shape, both advance modes, moved main, dirty checkout, tags), `tests/services/runs/test_journal.py`, `tests/services/runloop/test_integration.py` (three tickets give three tagged squash commits with green gates rerun at each, plus PROGRESS entries; main moved before integration, and moving during the advance once and three times; gates failing after the merge; conflict resolved, markers left, a second conflict; dirty checkout then `integrate_ticket`; junk left out and listed, `.env`, `.env.example`, a 6 MB file; an existing tag; hold mode; a git error mid-squash), `tests/services/runloop/test_integration_crash.py` with `crash_child.py` (`os._exit(1)` after each journal state, then recovery twice; a dirty checkout and a mid-merge main checkout during recovery), the notes split in `tests/services/context/test_render.py`, `run.integration` validation, the API endpoint and `spool run integrate`.
