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

## Progress

## T16 · Template library

- `services/templates/` (new): the `spoolhq-template.yaml` contract (`contract.py`), built-in names, local folders and git URLs resolved to a commit (`sources.py`), Copier without trust plus `git init` and the first commit, with clean-up on failure (`generate.py`), and the contract check through T11's gates (`check.py`). Copier 9.19.1 (MIT) is the one new dependency.
- `spool init --template SOURCE [--template-ref REF]` generates into a new or empty `--repo`, commits `chore: apply template <name>` and fills `project.yaml`'s `commands` and new `template` block (`name`, `source`, `ref`); the description goes to the workspace's `TEMPLATE.md`, which `spool plan generate` (and the API) use when no description is given. `spool templates list|check`.
- The built-in `fastapi-react` template (`daemon/src/spoolhq/templates/fastapi-react/`): FastAPI, SQLAlchemy 2, Alembic, pytest (80% floor), ruff, mypy strict and import-linter layers in `backend/`; React, Vite, strict TypeScript, Vitest, ESLint, Prettier and Feature-Sliced Design enforced by eslint-plugin-boundaries in `frontend/`; an `items` example through every layer, a justfile, CI, `CLAUDE.md`, `PROGRESS.md`, `DECISIONS.md`, `.gitignore` and `.env.example`. It passes its own gates with no agent (about 10 s locally with warm caches).
- Docs: new `docs/templates.md`; `project-yaml.md`, `planner.md`, `architecture.md`, `testing.md`, the docs index, the README and `templates/README.md`; DECISIONS 221–231.
