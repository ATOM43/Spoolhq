### T35 · Project creation job

The daemon creates a project from a template, an existing repo or an empty repo, step by step, and rolls back what it created on failure. *Depends on: T34, T16 · 2 h*

- `POST /api/projects` returns 202 with a job id. Body: `name` (`^[a-z][a-z0-9-]{0,39}$`), `source` (`template` / `existing` / `empty`), an absolute `repo_path`, `template` (a name from `GET /api/templates` only, no git URLs or local paths), `commands` (`install`, `lint`, `test`; optional for `empty`), optional `git_remote`, `merge_preset` and `clickup_list_id`. Validation errors return 422 with the field before any job starts; `spool init` uses the same service.
- Path safety: refuse `/`, the home folder, anything inside the projects folder, the worktrees folder or `~/.spoolhq`, symlinked targets, a dirty existing repo and a duplicate name.
- Steps: create workspace → prepare repo (Copier, check only, or `git init -b main`) → check commands through the gates (install 600 s, lint and test 300 s) → initial commit. Each step reports its state, duration and, on failure, a fixed message, trimmed output and the request field that caused it.
- Rollback on failure or cancel: delete only the paths the job created, in reverse order, never following symlinks; an existing repo is never touched. The outcome is recorded in the job.
- `GET /api/jobs/{job_id}` and `POST /api/jobs/{job_id}/cancel`; jobs are kept in memory for 1 hour after they end.
- Stack commands become optional in `project.yaml`; a project without a `test` command can't run tickets. Merge presets map onto `merge_policy`. `GET /api/templates` adds a one-line `summary`.

Done when:

- [ ] A project can be created from a template, an existing repo and an empty repo through the API
- [ ] A failing step rolls back everything SpoolHQ created and never touches an existing repo
- [ ] Unsafe paths and template sources are refused before any job starts
