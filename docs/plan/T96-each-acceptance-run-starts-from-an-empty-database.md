### T96 · Each acceptance run starts from an empty database

Every gate that starts the application gets its own new, empty data directory in `SPOOLHQ_DATA_DIR`, so a case that counts rows gives the same result on every run. *Depends on: T92 · 3 h*

- Before a gate starts the app (acceptance, smoke, the contract check's `start`), create an empty directory outside the worktree, pass it as `SPOOLHQ_DATA_DIR` in the child's environment, and delete it when the gate ends, also on a failure or a cancel. Two gates in one attempt never share one.
- `docs/templates.md`'s contract: an app keeps all mutable state under `SPOOLHQ_DATA_DIR` when it is set and starts cleanly on an empty one; this is what makes acceptance cases repeatable.
- `fastapi-react`'s backend puts its database there, falling back to `backend/app.db` when unset.
- If a `before` step's non-GET request succeeded and the directory is still empty, the acceptance gate is `not_checked`, naming the variable; never passed. Structural only: no response text or project file is read.
- No gate reads or writes the app's data in the worktree; the project's existing data is never deleted, reset or modified.
- The gate's output names the directory and that it started empty; `spool` and the Gates panel show the `not_checked` case with icon, label and reason.
- Out of scope: reading an id from a list (T93), withdrawn or empty cases (T94), the matcher (T92), declined items (T90), the gate order, failure classes and attempt cap, and any `reset` command.

Done when:

- [x] Every gate that starts the application gets its own fresh, empty directory outside the worktree, passed as `SPOOLHQ_DATA_DIR` and removed afterwards on every exit path <!-- check: gate:test -->
- [x] Running the same counting case twice in a row gives the same result, with T11 named in the test <!-- check: gate:test -->
- [x] `SPOOLHQ_DATA_DIR` is in the template contract in `docs/templates.md` <!-- check: diff -->
- [x] `fastapi-react` honours it, falls back when unset, and passes its own cases twice in a row <!-- check: gate:test -->
- [x] A project that ignores it yields `not_checked` with the reason, never a pass <!-- check: gate:test -->
- [x] No gate writes into the worktree; `git status` there is clean afterwards <!-- check: gate:test -->
- [x] The gate output names the directory and that it started empty <!-- check: gate:test -->
- [x] Plan.md, the T96 file and the totals are updated, with T96 before T93 <!-- check: diff -->
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

## Progress

`services/gates/datadir.py` holds `fresh_data_dir`: a `TemporaryDirectory` (`spoolhq-data-*`) in the system temp folder, added to the child's environment as `SPOOLHQ_DATA_DIR` and removed by the context manager on every exit, an exception included. `run_acceptance` wraps all of its cases in one; `run_gates` wraps the smoke command in another (`_smoke_gate`); `check_start` wraps the contract check's `start`. So every caller gets it: the run loop's attempt gates, the integration's gate run, `spool gates run` and `spool templates check`. Decision 665.

The acceptance log starts `data directory: SPOOLHQ_DATA_DIR=<path> (new and empty at the start)`; a failed or not-checked excerpt includes that line, and smoke's log ends with it (its excerpt starts with it when smoke fails). If a `before` step's `POST`/`PUT`/`PATCH`/`DELETE` got a 2xx and the directory is empty once the app is stopped, the gate is `not_checked` with a reason that names the variable and what to change. `HEAD` and `OPTIONS` don't count, nor a case's last request. Decision 666. `spool run`'s gates line reads `? acceptance not checked: …` in that case. The Gates panel has a real `not_checked` state (question-mark icon, "Not checked", opened to show the reason), replacing the T39 shortcut that showed it as skipped. Decision 668.

`fastapi-react`'s `Settings` overrides `database_url` with `SPOOLHQ_DATA_DIR/app.db` when the variable is set, over `APP_DATABASE_URL` and `.env`. Unset, it stays `backend/app.db`. Decision 667. `docs/templates.md` has the contract section; `docs/gates.md` describes the directory and the check.

**Where the data went, and what happens to it now.** During a gate run, a `fastapi-react` app wrote to `backend/app.db` in the worktree (`sqlite:///./app.db`, relative to `backend/`). SpoolHQ never reads, resets or deletes that file. An app that honours the variable just never opens it during a gate. An app that doesn't still writes there, and its acceptance gate is now `not_checked`.

**Measured.** Ran on a scratch clone of the dogfood worktree at `spool: T11 attempt 8`, with the new gate code; the worktree itself was not touched. As committed, the app predates the contract, and the `?status=Open` case came back `not_checked` on both runs, naming `POST /api/demands`. Each run still added three demands to the clone's `backend/app.db`: 6 after two runs. With the template's eight-line validator added to the clone's `config.py`, the case **passed twice in a row**, and the clone's `app.db` stayed at 6 rows. A freshly generated `fastapi-react` project passed `just smoke` with the variable set: `app.db` went to the data directory, and `.smoke/` held only `backend.log`. It also passed a create-then-count case twice in a row, with no new file in the repository (`tests/templates/test_fastapi_react.py`).

**Smoke.** It was not hit by the counting leak: `smoke.js` deletes `.smoke/` and points `APP_DATABASE_URL` at `.smoke/smoke.db` on each run. But that state lived in the worktree (git-ignored), and a project whose smoke command doesn't clean up would leak like acceptance. Now it gets its own directory, and under a gate the template's database goes there.

Tests: `tests/services/gates/test_datadir.py` covers the directory's location, deletion on pass, failure and cancel, the T11 regression (fails without the fix), the ignoring app, all-GET `before` steps, a clean `git status --ignored` in the worktree, smoke vs acceptance directories, the smoke excerpt, and `check_start`. `fake_app.py` now persists its state, to `SPOOLHQ_DATA_DIR` or (in `ignore` mode) the working folder. Seven exact-excerpt assertions in `test_acceptance.py` now drop the data-directory line. `test_quality.py` covers the phase line; `RunDetails.test.tsx` covers the panel row.

**Other state carried between attempts of one ticket**, found while doing this and not changed here:
- The worktree itself is reused across attempts. Anything the app or a gate writes there and git ignores persists: `.smoke/`, `backend/coverage.xml` (the test guard reads it, and a stale one survives if the test command stops writing it), `node_modules`, `.venv`, caches like `.pytest_cache`, `.ruff_cache` and `.mypy_cache`.
- The `test` gate doesn't get a data directory. A project whose tests write to the default database (not the template's, which uses `tmp_path`) carries test data between attempts and into the app's `backend/app.db`.
- Anything outside the worktree that the app uses (a home-folder cache, a system database) is out of reach of this ticket; only the contract asks the app to keep it under the directory.
