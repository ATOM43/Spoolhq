### T136 · The plan has one layout, in the repository or on the machine

Separate the plan from the run data, so that the plan can live in the repository. *Depends on: T135 · 4 h*

- Code that needs a project's folder asks for either the plan or the run data. This comes first and changes no behaviour. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- The plan's folder is `.spoolhq/` in the repository or a folder in the workspace, with the same layout.
- `project.yaml` is split into shared and local settings; a shared file with a local-only setting is refused by name.

Done when:

- [ ] Existing projects work unchanged
- [ ] A project whose plan is in the repository can be read and run; approving and editing come with T137
- [ ] A shared file with `base_url`, unattended mode or extra sandbox paths is refused
- [ ] No link in `.spoolhq/` is followed
- [ ] `just lint` and `just test` pass locally, and the work is pushed
