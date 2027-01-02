### T178 · Bigger tickets, as a setting

A ticket's size is its changed lines only, up to a limit that each project can set, and hours limit nothing. *Depends on: T135 · 3 h*

Where this comes from: in a benchmark SpoolHQ split a small app into nine tickets. One plain session built the same app in one go, scored slightly better and used about a seventh of the tokens. Each ticket pays for its own session, checks and review, and nearly the same panel was written three times. Two planners had estimated the same work at 1 and at 8 hours, so hours say nothing about size.

Scope:

- **The setting** `context.max_ticket_lines`: a whole number from 200 to 5000, 2500 by default, in the shared settings. It never asks for a confirmation.
- **The planner's rule on size** takes its limit from there, in the prompt and in the check. A ticket is the largest piece that one agent can hold in one session and finish with its tests passing. Work on the same files belongs in one ticket. About 10 "Done when" items for each 800 lines, at most 40. The three reasons to split stay.
- **Hours limit nothing.** A planned estimate is kept between 0.5 and 40 and never costs a plan. `small_tickets` counts lines only, against a quarter of the setting. The app's form takes 0.5 to 40 h. Drafting single tickets keeps its 8 h.
- **Room for a bigger ticket**: the implementer gets 250 turns and 5,400 s, the reviewer 60 turns and 1,800 s, and a diff may have 400,000 characters. A longer one shows the files that aren't tests first.
- Out of scope: `merge_policy.max_diff_lines`, a form for the setting in the app, totals and the critical path.

Done when:

- [x] The size of a ticket is one setting, 2,500 lines by default, and the planner's prompt and its check both follow it
- [x] No number of hours splits, refuses or flags a planned ticket
- [x] A ticket of that size fits the implementer's turns and time, and the reviewer sees its code before its tests
- [x] An existing project works without changing its settings
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

`context.max_ticket_lines` reaches the planner's prompt, `check_task` (through `Task`) and `small_tickets`. An estimate is moved into 0.5 to 40 by a validator of `PlannedTicket`, so it is never asked about. `trim_diff` takes the project's `gates.test_paths` and puts the files that match them last; the reviewer, `spool review` and the block resolver pass them. New projects get the setting written into their `project.yaml`, like the rest of `context`; a file without it stays as it is.

**Measured** with two real planning runs (`claude-opus-5-6`, one each, without a design run) of the same invented task, an app for the plots of a community garden with six pages and an import, in a small existing repository:

| `max_ticket_lines` | Tickets | Expected lines | "Done when" items | Estimate |
| --- | --- | --- | --- | --- |
| 800 | 2 | 620 and 600 | 18 and 21 | 14 h and 14 h |
| 2500 | 2 | 1,200 and 600 | 25 and 17 | 16 h and 8 h |

Both planned two tickets. With 2500 the first one is twice as big, but the whole would have fitted into one ticket and was split all the same. So one run each doesn't show that the setting lowers the number of tickets. Estimates of 14 and 16 hours, which were errors before, went through without a second question.

**Not checked:** whether an implementer finishes a ticket of 2,500 lines in 250 turns and 90 minutes, and how a reviewer does with a diff near 400,000 characters. No ticket was implemented. Decision 1094.
