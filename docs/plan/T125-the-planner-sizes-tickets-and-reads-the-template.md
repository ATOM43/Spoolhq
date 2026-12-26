### T125 · The planner sizes tickets by the work and reads the chosen template

A small app was planned as 14 small tickets, from a template that the planner couldn't read. *Depends on: T123 · 4 h*

- The planner makes as few tickets as the work allows, up to 8 h each, and splits only for named reasons; the same in short for drafts from a request.
- A `small_tickets` warning for a plan of many small tickets.
- While a chosen template waits for approval, the planner works in a private copy of the project with the template in it, made by approval's own rules and deleted afterwards.
- A file in the template's way ends the plan before the planner starts.
- `allow_deletions` entries are checked against the files the planner could see: asked about once, then an `unmatched_deletions` warning.

Done when:

- [x] The planner is told to plan as few tickets as the work allows, up to 8 h each, with the reasons that justify a split
- [x] A plan with many small tickets shows a warning that doesn't block
- [x] With a chosen template, the planner reads the project exactly as the first ticket will find it
- [x] The repository stays unchanged until approval, and no temporary folder is left behind
- [x] A deletion entry that matches no file is asked about once, then shown as a warning
- [x] Other kinds of projects plan as before, apart from the size rule
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Size: `MIN_ESTIMATE_H` 0.5 and `MAX_ESTIMATE_H` 8 in `services/planner/model.py`, the rule in `planner.md.j2` and `ticket-draft.md.j2`, both warnings in `services/planner/draft_warnings.py`, shown by the overview, the CLI and the draft banner.
- View: `services/stack/view.py` (`planner_files`). `apply.py` now has `template_changes`, `add_file` and `cannot_apply`, which both use. `run_git` takes an `index`, and `user_cache_dir` in `core/config.py` is shared with the gates' cache.
- Deletions: `check_plan` takes the files and puts what matched nothing in `CheckedPlan.asked`, next to a missing screen; `plan.json` keeps what is left.
- Found on the way: Codex doesn't start outside a git repository, so the view is an empty one.
- The design run still works without the template's files. `task.md` still says 1.5 to 4 hours: it is the original task, not the documentation.
- No run with a real model.
