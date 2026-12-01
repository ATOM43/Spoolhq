### T07 · Run log and event bus

A record of every attempt that survives crashes. *Depends on: T02 · 2 h*

- SQLite in the workspace (`.orch/state.db`): runs, attempts, append-only events, token cost.
- Each attempt keeps its transcript, gate output, diff and review verdict under `runs/<ticket>/<attempt>/`.
- An in-process event bus; the API streams it from T19.
- On startup, runs left running by a crash are marked interrupted.

Done when:

- [ ] Killing the daemon mid-run and restarting shows the run as interrupted, not running
- [ ] Every attempt's files can be found from its database row
