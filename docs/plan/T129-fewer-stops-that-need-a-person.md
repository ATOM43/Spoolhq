### T129 · Fewer stops that need a person

Real unattended runs stopped on tickets that were nearly done: a review that found something new each time used up the retries, and the resolver had to decline clear but unfinished work. *Depends on: T126, T127, T128 · 4 h*

- A review round that solved everything asked before is free; `limits.max_reviews` (6) ends a ticket whose reviews always find something new. The reviewer names an earlier problem that is still there in `repeats`.
- The resolver can send work back with a note. It changes nothing that was asked, so the merge isn't held. `limits.max_resolutions` becomes 3.
- A new project's `just install` downloads what its tests need, and the implementer knows which tests it can't run.
- An egress check that fails pauses the run instead of blocking the ticket.
- Four limits on the project's Settings tab, with a reset to the defaults.
- Out of scope: gates, the test guard and the merge rules; the other limits in the app; network for the agent.

Done when:

- [x] A ticket whose reviews are all solved one by one isn't blocked by `review_retries`, and `max_reviews` still ends it
- [x] The resolver can send clear but unfinished work back with a note, and can't change what was asked by doing so
- [x] A new project's install downloads what its tests need, and the implementer knows which tests it can't run
- [x] A broken SpoolHQ pauses the run instead of blocking tickets
- [x] The four limits can be changed and reset in the project's settings
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Free rounds: `made_progress` in `runloop/retries.py` reads `progress`, which `runloop/failures.py` stores on the attempt when it compares two reviews (840). The ticket's text could be read as making the first rejection free as well; its own test, blocked after 2 retries as today, rules that out, so the first rejection counts.
- Most attempts of one ticket without a person: 4 rounds of 9 = 36 by default, 11 rounds of 30 = 330 with every limit at its maximum. Interrupted attempts and those without an agent aren't counted.
- Sending back: `send_back` in `runloop/resolver_answer.py`, `can_send_back` in `runloop/resolutions.py` (841, 842).
- The pause: `UnsafeSandboxError` in `agents/runner.py`, raised by the Codex runner and handled where a lost agent is (843). The model check reports the backend as unavailable for it.
- Prompts: `offline` in the implementer's, numbered `<asked_before>` in the reviewer's, two versions of the resolver's (844).
- The app: `features/limits-settings`, the numbers in `entities/run/model/limits.ts`; `WithReason` moved to `shared/ui` so both settings sections use it (845).
- Not run with a real model.
