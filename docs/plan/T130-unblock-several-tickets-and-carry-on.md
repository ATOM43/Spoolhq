### T130 · Unblock several tickets and carry on

Five tickets blocked for one reason that was already fixed had to be unblocked one by one, a new project's plan failed because no model was set, and the header didn't say whether one ticket or the whole plan runs. *Depends on: T129 · 4 h*

- Several blocked tickets are unblocked with one note, wait in a queue and run in plan order; then Run all goes on, or the run stops. It also works while Run all is going.
- The header says what runs, and after a single ticket that others are ready.
- A default backend and model for new projects in the app's settings; a project whose agents can't start says why.
- Smaller fixes: a corrected "Done when" item shows its new text and verdict, the UI spec label, the deletion list of an existing ticket, every planner problem code in the drafts API, `draft --save` keeps `allow_deletions`, and images can be dropped in the Spec tab.
- `limits.max_reviews` becomes 4 (1 to 10) and `limits.max_resolutions` 2 (0 to 3); the token budget per ticket is in the Limits section.
- Out of scope: more than one agent at a time; the gates, reviews and merge rules.

Done when:

- [x] Several blocked tickets can be unblocked with one note, and Run all carries on by itself
- [x] A ticket can be unblocked while Run all is running
- [x] The header shows whether one ticket or the whole plan runs
- [x] A new project starts with the user's default backend and model
- [x] A project that can't start its agents says why before anything is clicked
- [x] The six smaller fixes work
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- The queue: `services/runs/queue.py` (events on the blocked run), `runloop/queue.py` (what the API and the worker use) and `runloop/worker.py`, the worker thread moved out of `loop.py` (846, 847).
- The mode of a run is recorded, and a resumed Run all carries on (848).
- Limits: at most 21 attempts of one ticket without a person by default, 84 with every limit at its maximum; before, 36 and 330 (849). The token budget already existed and counts for subscription backends too. Codex reports its tokens only when a turn ends, so there it stops the next attempt, not the running one.
- Defaults and `agents_problem`: `[agents]` in `config.toml`, `api/agents_problem.py` (850, 851). `needs_model` is only true for a role on the project's default backend, the one the user's default can help.
- Items as they are judged: `runloop/judged.py` (852).
- The app: `features/agent-note` (one or several), `widgets/ticket-list/ui/BlockedBar.tsx`, `features/settings` (853, 854).
- Checked in a headless browser with a scratch daemon and the fake runner: three blocked tickets, two unblocked together, the third during Run all; all merged in plan order, then the next ready ticket ran.
- Not run with a real model. Dropping an image was not tried in the built app.
