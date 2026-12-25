### T121 · Planning runs beside the tickets, shows what it does, and can be cancelled

Planning takes about ten minutes and hides the tickets meanwhile; make it get out of the way, show what it does, and stoppable. *Depends on: T103, T111 · 4.5 h*

- New tickets are written under the ticket lock against the tickets that exist then; a number taken since moves to the next free one.
- The plan run records its steps and the agent's events, and can be cancelled on its own.
- `GET …/plan` gives the plan's own run, and `GET …/plan/ui-spec` the UI spec in parts.
- A planning panel above the ticket list: steps with times, latest activity, the UI spec, Cancel and Retry. Nothing else waits for the planner.

Done when:

- [ ] Tickets run, merge and can be edited or added while a plan is being generated
- [ ] A ticket changed or added during planning is never overwritten, deleted or given a second number
- [ ] New tickets can depend on existing ones in any status
- [ ] The planning panel sits above the list and shows each step with a running time, also after a reload
- [ ] It shows the agent's latest actions, and says so when nothing has happened for a minute
- [ ] The UI spec can be read while the planner still works, assumptions first, and from the draft banner afterwards
- [ ] Cancel planning stops only the planner, changes no ticket, and keeps a finished `UI.md`
- [ ] Every new state has loading, empty and error text, and all agent text stays plain
- [ ] Lint and tests pass, and CI is green on Linux
