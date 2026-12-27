### T134 · The plan covers the whole task and proves it with real values

Plans left routes and filters without any "Done when" item, proved little with numbers copied from the task, and never saw the user's own data files. *Depends on: T133 · 4 h*

- Code splits the task into numbered parts, and the plan's `coverage` names the items that prove each part, or why none does. What a person has to do or the plan leaves out is shown with the plan.
- Every declared route, query parameter and command is named by an item of its ticket.
- Data files in folders that the task names reach the planner without a setting, with each column's smallest and largest value and the totals. A ticket that reads them needs a value from them.
- Tickets give their `expected_lines`; above 800 the planner is asked to split, and `small_tickets` uses the number.
- What fails is asked about once, then stored in `plan.json` and shown as a warning. Nothing blocks approval.
- The prompts have examples in which the wrong reading gives a different result, and no value of the benchmark.
- Out of scope: judging whether an item really proves its part.

Done when:

- [ ] Every part of the task leads to a "Done when" item or a stated reason, and the plan shows what it doesn't build
- [ ] A route or a query parameter without an item is asked about once, then shown
- [ ] Data files that the task names reach the planner without any setting, with their smallest and largest values
- [ ] A ticket that reads the data needs a value from it
- [ ] Tickets above 800 expected lines are asked about
- [ ] No prompt contains a value of the benchmark
- [ ] Old plans, own prompts and other projects work as before
- [ ] `just lint` and `just test` pass locally, and the work is pushed
