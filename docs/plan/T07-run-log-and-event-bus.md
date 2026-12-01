### T07 · Run log and event bus

A record of every attempt that survives crashes. *Depends on: T02 · 2 h*

- SQLite in the workspace (`.orch/state.db`): runs, attempts, append-only events, token cost.
- Each attempt keeps its transcript, gate output, diff and review verdict under `runs/<ticket>/<attempt>/`.
- An in-process event bus; the API streams it from T19.
- On startup, runs left running by a crash are marked interrupted.

Done when:

- [ ] Killing the daemon mid-run and restarting shows the run as interrupted, not running
- [ ] Every attempt's files can be found from its database row

## Progress

## T07 · Run log and event bus

- `services/runs/`: the run log in `<workspace>/.spoolhq/state.db` (stdlib `sqlite3`, WAL, `synchronous=NORMAL`, foreign keys, 5 s busy timeout, one locked connection per `RunLog`, `BEGIN IMMEDIATE` per operation). Schema v1 (`runs`, `attempts`, `events`, append-only triggers, indexes) via `PRAGMA user_version` migrations; newer schemas and non-SQLite files are refused with the documented messages.
- `RunLog`: `start_run`, `set_run_status` (terminal statuses set `ended_at`, ended runs can't change), `start_attempt` (per-ticket numbers and `runs/<ticket>/<NNN>/` folders), `finish_attempt`, `record_usage` (tokens and micro-USD cost), `append_event` (JSON dicts up to 64 KiB), reads (`get_run`, `list_runs`, `list_attempts`, `run_usage`, `events_since`). Lifecycle events are written in the same transaction and published only after commit, in id order. `StrEnum`s for statuses and kinds, frozen dataclasses for results, UTC millisecond timestamps from an injectable clock.
- Attempt files: `write_artifact` (atomic) for `transcript.jsonl`, `gates.json`, `diff.patch`, `review.json` only; `append_transcript` (fsynced JSON lines); `attempt_files` resolves the row's `dir` and refuses one outside `runs/`.
- `EventBus`: synchronous, thread-safe fan-out with bounded per-subscriber queues, `run_id` filter, `lagged` + `last_id` for resync from `events_since`, optional `notify` callback; failing subscribers are isolated.
- Crash recovery: `recover_interrupted` marks other instances' `running`/`paused` runs and their running attempts `interrupted` in one transaction, one `run.interrupted` event each, idempotent.
- Daemon: `spool serve` takes the single-instance lock `~/.spoolhq/daemon.lock` (`fcntl.flock` / `msvcrt.locking`, pid in the file) before uvicorn starts; the lifespan generates a `daemon_instance`, opens a `RunLog` + `EventBus` per workspace (`RunRegistry` on `app.state.runs`), recovers each, logs and skips unreadable databases, and closes them on shutdown. `list_workspaces` added to `services/projects/`.
- CLI: `spool runs list <project> [--ticket] [--limit]` and `spool runs show <project> <run_id>` (new `cli/runs.py`), read-only and without the daemon. The table helper moved to `cli/common.py`.
- Docs: `docs/runs.md`, "Runs" in `docs/architecture.md`, README commands, DECISIONS 59–70.
- Tests: schema and migrations, append-only triggers, numbering across runs, lifecycle, usage sums, payload limits, files and path escapes, bus order/filter/lag/resync/isolation and 4 × 250 concurrent appends, persist-before-publish, recovery scope, a killed subprocess recovered by a new instance (integration), lifespan with a stale run and a corrupt database, the lock (in-process and against `spool serve`), and the CLI.
