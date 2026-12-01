### T04 · Project workspace and settings

One folder per project, with validated settings. *Depends on: T02 · 2 h*

- `orch init <name> --repo <path>` creates `~/orch-projects/<name>/` with `project.yaml`, `CONTEXT.md`, `tickets/` and `runs/`.
- `project.yaml` validated by Pydantic: repo path, default branch, stack commands (`install`, `test`, `lint`), agent model and budget, retry limits, merge policy, optional GitHub remote, optional tracker.
- Errors name the field, for example `project.yaml: git.remote: not a GitHub URL`.
- Code-facing notes (`PROGRESS.md`, `DECISIONS.md`, `CLAUDE.md`) live in the repo, because agents read them alongside the code.

Done when:

- [ ] `orch init` on an existing repo creates a valid workspace
- [ ] One test per required field shows a readable error when it is missing
