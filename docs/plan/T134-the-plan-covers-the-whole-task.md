### T134 · The plan covers the whole task and proves it with real values

Plans left routes and filters without any "Done when" item, proved little with numbers copied from the task, and never saw the user's own data files. *Depends on: T133 · 4 h*

- Code splits the task into numbered parts, and the plan's `coverage` names the items that prove each part, or why none does. What a person has to do or the plan leaves out is shown with the plan.
- Every declared route, query parameter and command is named by an item of its ticket.
- Data files in folders that the task names reach the planner without a setting, with each column's smallest and largest value and the totals. A ticket that reads them needs a value from them.
- Left out, because the change got bigger than planned: `expected_lines` per ticket, asking to split above 800, and `small_tickets` by lines.
- What fails is asked about once, then stored in `plan.json` and shown as a warning. Nothing blocks approval.
- The prompts have examples in which the wrong reading gives a different result, and no value of the benchmark.
- Out of scope: judging whether an item really proves its part.

Done when:

- [x] Every part of the task leads to a "Done when" item or a stated reason, and the plan shows what it doesn't build
- [x] A route or a query parameter without an item is asked about once, then shown
- [x] Data files that the task names reach the planner without any setting, with their smallest and largest values
- [x] A ticket that reads the data needs a value from it
- [ ] Tickets above 800 expected lines are asked about (left out, see Progress)
- [x] No prompt contains a value of the benchmark
- [x] Old plans, own prompts and other projects work as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

**The task's parts.** `services/planner/task_parts.py` splits the task into `S1`, `S2` and so on and checks the plan's `coverage`: one entry per part, with items that exist or a reason. The parts for a person and those out of scope are "Not built by this plan" in the app and in `spool plan show`.

**The declared interface.** `interface_items.py` looks for every route, query parameter and command of a ticket in its own items.

**The data.** `evidence.py` finds the committed data folders that the task names, and adds the totals and each numeric column's smallest and largest row. `data_values.py` asks for a number from the files that the task doesn't give.

**Asked once, then shown.** `task_checks.py` runs these three with the other questions. What stays is stored in `plan.json` under the tickets' final numbers. A ticket's warning goes when its file is edited.

**The prompts.** Rules for examples in which the wrong reading gives another result, no work for a person, and a library's loans instead of the benchmark's values.

**Left out: the ticket size** (part 4: `expected_lines`, the question above 800 lines, `small_tickets` by lines). With it the change was about 1,100 added lines of source, against a target of 800; without it, about 1,040. `small_tickets` still uses the hours, and the prompt names 800 lines without tests as the largest ticket.

**Real check.** One planner run each with Claude Code and Codex on an invented garden task with three CSV files, no `sample_data_dir`: 11 of 11 parts had an entry, nothing was asked, no warning stayed, and publishing and the screenshot were listed for a person. Claude said it hadn't opened the data files, and took its values from the evidence.

Decisions 875–880.
