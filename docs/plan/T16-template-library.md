### T16 · Template library

The same proven structure for every new project, instead of regenerating boilerplate. *Depends on: T04, T11 · 3.5 h*

- Templates are Copier projects from a local folder or a git URL. Unlike cookiecutter, Copier can update a project when its template improves.
- `orch init --template fastapi-react` generates the repo and fills the stack commands in `project.yaml`.
- First template: FastAPI, SQLAlchemy and pytest; React, Vite and TypeScript; a `justfile` with `install`, `dev`, `test`, `lint`; a `CLAUDE.md` with conventions; CI.
- Contract check: a template must declare its commands, and they must pass on a freshly generated project.
- The planner treats "apply template" as already done, so plans start at real work.

Done when:

- [ ] A generated project passes its own gates with no agent involved
- [ ] A template without a `test` command is rejected with a clear message
