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

## Progress

## T35 · Project creation job

- Plan: T35 split into T35 (this, 2 h) and T36 · New project dialog (2 h); T21 and T23 depend on T36; 35 tickets, 84.5 h; critical path T01 → T02 → T04 → T05 → T06 → T13 → T19 → T20 → T32 → T33 → T34 → T35 → T36 → T21 → T23 → T26 (36 h).
- `services/creation/`: request model and checks (name `^[a-z][a-z0-9-]{0,39}$`, built-in templates only, untrusted path refused if root, home, inside SpoolHQ's folders or a symlink; existing repo clean; duplicate name), four steps with state, duration, fixed message, trimmed output and the request field, rollback of recorded paths newest first without following symlinks, in-memory jobs kept 1 h.
- API: `POST /api/projects` → 202 `{"job_id"}` or 422 with the field; `GET /api/jobs/{id}`, `POST /api/jobs/{id}/cancel`; `GET /api/templates` adds `summary`; the project detail reports `idle.code = "no_commands"`. TS client regenerated.
- `spool init` runs the same job in the foreground (`--source`, `--install/--lint/--test`, `--merge-preset`, `--clickup-list`); `--branch`, `--template-ref` and folder/URL templates are gone from it (`spool templates check` keeps them). `init_from_template` removed.
- Stack commands optional in `project.yaml`; without `test` the run loop and planner refuse with "Set the stack commands in project.yaml first". Unset gates are skipped. `try_command`/`run_process` take a cancel event.
- Merge presets: `direct_unless_risky` = defaults, `always_pr` = `protected_paths: ['**']`, `always_direct` = `max_diff_lines: 100000` + `protected_paths: []`.
- Desktop: the old dialog's model adapted to the job API (UI unchanged until T36); the panel shows the `no_commands` reason.
- Tests: each source end to end, a forced failure after every step for every source (tree and git state unchanged), an empty folder kept, symlinks not followed, cancel during commands, a failing test command (`commands.test`, first failure line), path, template and name refusals with no job, presets and their decisions, CLI and API workspaces identical, 1 h retention.
- Docs: `api.md` (creating a project, rollback, presets), `templates.md`, `project-yaml.md`, `architecture.md`, README, `task.md`; DECISIONS 337–344.
