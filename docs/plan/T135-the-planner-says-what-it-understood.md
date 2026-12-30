### T135 · The planner says what it understood, and sizes tickets by lines

A plan misread one rule of the task, and the tickets, the tests and the reviewer all followed it; one sentence before approval would have shown it. Hours said nothing about a ticket's size. *Depends on: T134 · 3 h*

- The example in the UI spec's prompt is a library app instead of the benchmark's own screens, and the test of the forbidden words covers the benchmark's subject.
- The plan's `understood` lists how the planner read the rules that would make the result wrong if misread: what the task says (`stated`) and what the planner chose (`assumed`), each with the parts of the task it rests on.
- Code checks the form only. What fails is asked about once and then left out.
- The draft's banner, `spool plan show`, `spool plan generate` and the API show it, the assumed ones first. It never blocks a plan, an approval or an unattended run, and stays in `plan.json` after approval.
- Each ticket gets `expected_lines`. Above 800 the planner is asked once to split it, then a `large_ticket` warning stays; `small_tickets` counts lines instead of hours.
- Out of scope: judging whether an entry is right.

Done when:

- [ ] No prompt describes the benchmark's app or contains its values
- [ ] A draft plan shows what the planner understood, with its own assumptions first
- [ ] Each entry names the part of the task it rests on
- [ ] It never blocks a plan, an approval or an unattended run
- [ ] Tickets above 800 expected lines are asked about, and `small_tickets` counts lines
- [ ] Old plans and own prompts work as before
- [ ] `just lint` and `just test` pass locally, and the work is pushed
