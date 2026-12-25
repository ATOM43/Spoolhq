### T123 · The plan chooses the template of an empty project

A project from an empty repository can be planned from its spec alone: the plan chooses a built-in template, and approving it applies the template. *Depends on: T121, T122 · 3 h*

- Only for a repository without code, commands or a template; every other project behaves as before.
- One short read-only run of the planner's backend picks a built-in by name; the commands come from its contract. The choice is kept while the spec stays the same.
- A new first step "Choosing the stack"; the design run and the planner work with the settings as they will be, and nothing in the repository or `project.yaml` changes while planning.
- Approval renders, copies and commits the template, sets the commands and moves the tickets to ready, or changes nothing.
- The draft banner, the approve dialog and both `spool plan` commands show the choice.

Done when:

- [x] An empty project with only a spec gets a plan without anyone editing `project.yaml`
- [x] The template and the reason are shown with the draft before anything is applied
- [x] Approving puts the template in and sets the commands; a failed approval changes nothing
- [x] The user's own files and settings are never overwritten
- [x] When no template fits, the message says why and what to do
- [x] Projects with commands behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Daemon: `services/stack/` (new): `choice.py` (when, the stored choice, the settings in memory), `choose.py` (the agent), `apply.py` (approval, with an undo for each step). `approve_plan` applies it around the ticket files, so the app and the CLI share one path. `commit_paths` in `services/git/integrate.py` commits only the listed paths; `contract_settings` in `services/templates/contract.py` is now shared with the creation job.
- Desktop: the step in `model/planning.ts`, listed only once it has an event; the stack in `PlanBanner.tsx` and its approve dialog. Approving also reads the project's settings again.
- The fake runner got the scenario `stack`; every scenario chooses the first built-in template for an empty project.
- Settled where the ticket was silent: a starter spec is refused with "Write a spec first" before an agent runs; a tracked `.gitignore` with uncommitted changes is refused, since the commit would take them along; template files that the user's `.gitignore` covers are committed all the same; `project.yaml` spells out its defaults, so a value counts as set by the user when it differs from the default.
- Known limits: a daemon killed in the middle of an approval puts nothing back. The template's commands are first run by the first ticket's gates.
- Decisions 784 to 787.
