### T135 · The planner says what it understood, and sizes tickets by lines

A plan misread one rule of the task, and the tickets, the tests and the reviewer all followed it; one sentence before approval would have shown it. Hours said nothing about a ticket's size. *Depends on: T134 · 3 h*

- The example in the UI spec's prompt is a library app instead of the benchmark's own screens, and the test of the forbidden words covers the benchmark's subject.
- The plan's `understood` lists how the planner read the rules that would make the result wrong if misread: what the task says (`stated`) and what the planner chose (`assumed`), each with the parts of the task it rests on.
- Code checks the form only. What fails is asked about once and then left out.
- The draft's banner, `spool plan show`, `spool plan generate` and the API show it, the assumed ones first. It never blocks a plan, an approval or an unattended run, and stays in `plan.json` after approval.
- Each ticket gets `expected_lines`. Above 800 the planner is asked once to split it, then a `large_ticket` warning stays; `small_tickets` counts lines instead of hours.
- Out of scope: judging whether an entry is right.

Done when:

- [x] No prompt describes the benchmark's app or contains its values
- [x] A draft plan shows what the planner understood, with its own assumptions first
- [x] Each entry names the part of the task it rests on
- [x] It never blocks a plan, an approval or an unattended run
- [x] Tickets above 800 expected lines are asked about, and `small_tickets` counts lines
- [x] Old plans and own prompts work as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

**The example.** The UI spec's example, in the prompt and in `docs/ui-spec.md`, is a library app with Loans, Readers and Reminders. Two `/compare` routes in the planner's and the acceptance prompts are gone. The word test covers the benchmark's subject; no prompt needs an exception.

**What the planner understood.** `services/planner/understood.py` checks the form of `understood`, and `task_checks.py` asks about it with the other questions. When two answers are compared it counts only if everything else is equal. Good entries go to `plan.json`, each with the first words of its parts, and show in the banner (`Understood.tsx`), in `spool plan show` and `generate`, and in the API. With none left, `not_understood` says so.

**After approval** the entries stay in `plan.json`: approval writes no record of the whole plan.

**Ticket size.** `expected_lines` per ticket, in `plan.json`. Above 800 it is asked about once, then a `large_ticket` warning stays until the file is edited. `small_tickets` counts lines when every draft has a number, else hours.

**Real check.** One planner run each with Claude Code (`claude-opus-5-6`) and Codex (`gpt-6.2-sol`) on an invented watering list that doesn't say whether a plant is due on the last day of its interval, nor what happens to a plant that was never watered. Both open rules came back as `assumed` from both. Claude gave 8 assumed and 1 stated entry, Codex 7 and 2.

Decisions 881–886.
