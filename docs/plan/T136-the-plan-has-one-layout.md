### T136 · The plan has one layout, in the repository or on the machine

Separate the plan from the run data, so that the plan can live in the repository. *Depends on: T135 · 4 h*

- Code that needs a project's folder asks for either the plan or the run data. This comes first and changes no behaviour. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- The plan's folder is `.spoolhq/` in the repository or a folder in the workspace, with the same layout.
- `project.yaml` is split into shared and local settings; a shared file with a local-only setting is refused by name.

Done when:

- [x] Existing projects work unchanged
- [x] A project whose plan is in the repository can be read and run; its approved tickets come with T150, approving and editing with T137
- [x] A shared file with `base_url`, unattended mode or extra sandbox paths is refused
- [x] No link in `.spoolhq/` is followed
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Done on 2026-12-30, without its last part: at about 1,230 added lines it was well over the planned 900, so approved tickets from the commit and their state file are [T150](T150-approved-tickets-come-from-the-repository.md).

- Code outside `services/projects` asks for `run_data_dir` or for a `Plan`; only `services/tickets` opens ticket files. `scripts/check_plan_access.py` keeps it so. A test compares every plan file of a project on the machine with a copy recorded before this ticket, from creating it to deleting it.
- With `plan: repository` and `SPOOLHQ_DEV_REPO_PLAN=1`, the shared settings and the spec come from `.spoolhq/` in the default branch's last commit. Without the variable the project doesn't load and nothing runs; other projects load as before.
- The settings are in two columns. A key in the wrong file is refused by name, and the problems of both files are listed together. Local settings can be saved. Saving a shared setting or the spec, approving a plan and applying a template are refused before anything is written.
- Links, submodules, files over 1 MB, text that isn't UTF-8 and YAML aliases are refused with their path.
- A fake run with the settings in the repository and the ticket in the workspace merges, and `.spoolhq/` in the repository stays the same.

Treated as run data although they belong to a plan: `TEMPLATE.md`, `UI.md`, `prompts/`, `setup.json`, `stack.json`, `plan.json`.

For later tickets: an agent's change to `.spoolhq/` still merges until T137 protects it. `TEMPLATE.md` and `setup.json` stay on one machine, so a second clone lacks them. `gates.acceptance.start` is a command too, so T139 has to confirm it as well. The app puts `project.yaml: ` before an error of the shared file.

Decisions 889–893.
