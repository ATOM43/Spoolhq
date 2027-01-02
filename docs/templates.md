# Templates

A template is a project skeleton a new project's repository is generated from (`spool init --template`, or **Start a new project** in the app's Open project). The generated repo already installs, lints and tests clean, so the planner starts from real work instead of setup. Templates are [Copier](https://copier.readthedocs.io/) templates with one extra file, `spoolhq-template.yaml`, that tells SpoolHQ the template's name, a description for the planner and the gate commands.

The code is `services/templates/`: the contract in `contract.py`, sources in `sources.py`, the Copier call and `git init` in `generate.py`, and the contract check in `check.py`. It may import `services.projects`, `services.gates` and `services.git` (an import-linter contract forbids the rest). The creation job (`services/creation/`), `services/stack/` and `spool templates list|check` (in `cli/templates.py`) call it.

## Sources

`spool templates check` and `spool init --template` take any of these (`--template-ref` for a git ref); `POST /api/projects`, whose input comes from the app's webview, takes **only a built-in name**, since a template can run code. A folder or URL template passes the same no-trust check as a built-in before it renders:

| Source | Looks like | `template.ref` in `project.yaml` |
| --- | --- | --- |
| A built-in name | `fastapi-react`: no `/`, `\`, leading `.` or `~` | SpoolHQ's package version |
| A local folder | `./my-template`, `~/templates/api`, `/srv/tpl` | the resolved commit if it is a git repository (cloned like a git URL, so uncommitted changes are not rendered), otherwise none |
| A git URL | a URL with a scheme (`https://`, `ssh://`, `file://`), `git@host:path`, `gh:owner/repo`, or anything ending in `.git` (a local bare repo works) | the resolved commit |

Built-ins ship inside the package, under `daemon/src/spoolhq/templates/<name>/` (package data, like the prompt templates). `spool templates list` shows them with their descriptions. An unknown name is refused with `unknown template 'x'; spool templates list shows the built-in ones`.

For a git URL, or a local folder that is a git repository, SpoolHQ clones it once with its own git runner (hooks disabled), resolves `--ref` (a branch, tag or commit; without it, the repository's default branch) to a commit, and prints the source and commit **before generating**:

```text
template: https://github.com/me/tpl.git at commit 3f2a…
```

SpoolHQ checks that commit out into a temp folder and removes its `.git`, so Copier renders exactly that commit as a plain folder and never runs git itself: Copier's own clone would use the user's global git config, including a `core.hooksPath` with checkout hooks. The answers file then records the git URL as `_src_path` and the commit as `_commit`, not the temp folder. `--ref` with anything but a git URL or a local git repository is an error. Clones (and every fetch and push) run ssh with `BatchMode=yes`, so a passphrase-protected key without an agent fails at once; a `GIT_SSH_COMMAND`, `GIT_SSH` or `core.sshCommand` of your own is kept, with one warning that a passphrase prompt could hang until the timeout.

## The contract: `spoolhq-template.yaml`

At the template root; it is never copied into the generated project (SpoolHQ passes it to Copier's `exclude`, and templates should list it in `_exclude` too).

```yaml
name: fastapi-react
description: >   # given to the planner; plain text, at most 2,000 characters
  A FastAPI backend and a React frontend ...
commands:
  install: just install
  lint: just lint
  test: just test
  dev: just dev     # optional
  format: just format               # optional
  format_check: just format-check   # optional; needed with format
  smoke: just smoke # optional
  start: just start # optional
  lock: just lock   # optional; needed for an agent to add a dependency
coverage_report: backend/coverage.xml   # optional
coverage_floor: 80                      # optional
sample_data: Inputs                     # optional
acceptance_dir: tests/acceptance        # optional
ui_report: true                         # optional
```

| Key | Required | Rules |
| --- | --- | --- |
| `name` | yes | Slug, like a project name. Used in the first commit's message. |
| `description` | yes | Non-empty plain text, at most 2,000 characters. Saved as the workspace's `TEMPLATE.md`; the planner reads it. |
| `commands.install`, `commands.lint`, `commands.test` | yes | Copied into `project.yaml`'s `commands`. Same rule as there: no shell syntax (`&&`, pipes, redirects…), see [gates](gates.md#no-shell). |
| `commands.dev` | no | Same rule. Documentation only: SpoolHQ never runs it and `project.yaml` doesn't store it. |
| `commands.format`, `commands.format_check`, `commands.smoke`, `commands.start` | no | Same rule. Checked by the [contract check](#the-contract-check) when declared, and copied into a generated project's `project.yaml` when declared (only the template sets them; the app's form doesn't). `format_check` is the formatter in check mode (non-zero when files would change, alters nothing), run by the [format gate](gates.md#format); a template declaring `format` declares it too (a test over the built-in templates checks). `smoke` is the [smoke gate](gates.md#smoke)'s command; `start` starts the app in a non-reload mode on the port given as its last argument and keeps running until stopped. |
| `commands.lock` | no | Same rule. Resolves the manifests and rewrites the lockfiles, and is the only thing allowed to write a lockfile ([run loop](run-loop.md#dependencies)). Like `install` it needs the network, so the agent never runs it: SpoolHQ runs it in the [gates' sandbox](gates.md#sandbox), through the same exact-match command path as the gates, after a ticket changes a dependency in a manifest and the change is approved, then commits the lockfiles as its own commit. Copied into a generated project's `project.yaml` when declared. The contract check doesn't run it (it would resolve against the network); a project without it can still change manifests, but a dependency change blocks the ticket with a message naming `commands.lock`. `fastapi-react` declares `just lock`: `uv lock --directory backend` then `pnpm --dir frontend install --lockfile-only`. |
| `coverage_report` | no | The report the `test` command writes (Cobertura XML or a JSON summary), a repo-relative path without `..`. Copied into `project.yaml` as `gates.coverage_report`, so the [test guard](gates.md#coverage) compares totals from the first ticket. |
| `coverage_floor` | no | Number from 0 to 100: the total no ticket may go below. Copied into `project.yaml` as `gates.coverage_floor`; without it a project has no floor. |
| `acceptance_dir` | no | Where its projects keep the tickets' acceptance cases, a repo-relative path without `..`. Copied into `project.yaml` as `gates.acceptance_dir` ([acceptance](gates.md#acceptance)). |
| `ui_report` | no | `true` when `commands.smoke` reports on the pages in `SPOOLHQ_UI_PAGES` ([the contract](gates.md#pages-and-the-app-shell)). Copied into `project.yaml` as `gates.smoke.ui_report`. |
| `sample_data` | no | The folder of sample data the template ships, a repo-relative path without `..`. Copied into `project.yaml` as `context.sample_data_dir`, so the [planner](planner.md#inputs) anchors criteria to its values. |

### `SPOOLHQ_DATA_DIR`

The app's side of the contract (decision 665). When a gate starts the app (`start` for acceptance cases, the `smoke` command, the contract check), SpoolHQ sets `SPOOLHQ_DATA_DIR` to a new, empty directory outside the repository. An application under SpoolHQ must, when the variable is set:

- keep **all** of its mutable state under that directory: database files, uploads, caches, anything a request can change;
- start cleanly when it points at an empty directory (create the database, run its migrations);
- let it win over its own settings, such as a database URL in `.env`.

Unset, the app keeps its usual locations, so local development is unchanged. This is what makes [acceptance cases](gates.md#a-fresh-data-directory-per-run) repeatable: every case starts from nothing, so a case that creates three rows and counts them sees three every time. **The app may be started many times in one gate run**, once for nearly every case that writes, and all starts count towards the gate's one time limit. So a start should be quick, a few seconds at most. An app that writes elsewhere is detected after a successful write leaves the directory empty, and its acceptance gate is `not_checked`, never passed. There is no `reset` command in the contract: SpoolHQ never deletes a project's data, it only points new state elsewhere.

Unknown keys are errors. Every problem is reported at once, one line each, in `project.yaml`'s style:

| Problem | Message |
| --- | --- |
| No file | `template 'x': no spoolhq-template.yaml at the template root; every template must have one (docs/templates.md)` |
| A gate command missing | `template 'x': spoolhq-template.yaml has no 'test' command; every template must declare install, lint and test` |
| Shell syntax | `template 'x': spoolhq-template.yaml: commands.lint: shell syntax isn't supported; put it in a justfile recipe` |
| Description too long | `template 'x': spoolhq-template.yaml: description: must be at most 2,000 characters, got 2,001` |
| Other field problems | `template 'x': spoolhq-template.yaml: <dotted.path>: <message>` |

`'x'` is the built-in name, the folder name or the repository name.

## No trust

Templates are code, so they get no trust. SpoolHQ never passes Copier's `unsafe`/`--trust`, and it gives Copier empty settings, so a trusted prefix in the user's own Copier settings (`COPIER_SETTINGS_PATH` or `~/.config/copier/settings.yml`) doesn't apply either. A template whose `copier.yml` (any of its YAML documents) sets `_tasks`, `_migrations` or `_jinja_extensions` is refused before anything is generated:

```text
template 'x' needs Copier tasks or extensions, which SpoolHQ doesn't run
```

Copier's own unsafe check runs too, so tasks or extensions pulled in through `!include` are refused with the same message. Copier (9.19.1) renders with its `SandboxedEnvironment`, a subclass of Jinja2's sandbox that also hides Pydantic's `parse_file`/`parse_raw`, Copier's settings loader and `PurePath.parser`; its loader refuses `{% include %}` of files outside the template root, and symlinks that point outside the template are refused unless the template sets `_preserve_symlinks` (then they are copied as links). What remains is what any template can do: write files into the new repository. The generated project's own `install`, `lint` and `test` then run as [gates](gates.md), which are not sandboxed yet.

## What `spool init --template` does

```sh
spool init <name> --repo <path> --template <built-in> [--install CMD --lint CMD --test CMD] [--remote URL]
```

It runs the [creation job](api.md#creating-a-project), the same one as the app: the workspace, then Copier non-interactively with the template's defaults and `project_name` set to the project name, then the stack commands (the template's own unless given) once each, then `git init --initial-branch=main`, stage everything and commit `chore: generate from <template> <ref>` through the integration commit helper (hooks and signing disabled, nothing written to any git config; your git identity is needed). Copier's answers file, `.copier-answers.yml`, is committed, so `copier update` can work later (SpoolHQ doesn't run it). `project.yaml` gets the commands, a `template` block (`name`, `source`, `ref`; see [project-yaml](project-yaml.md)), and the description goes to `TEMPLATE.md`.

`--repo` must not exist (its parent must) or be an empty folder. Any failed step [rolls back](api.md#rollback) what was created: the folder if SpoolHQ created it, its contents if it was empty before, and the workspace.

## Applied by a plan

A project whose repository has no code and no commands gets its template from the plan instead: the planner's backend [chooses a built-in](planner.md#choosing-the-stack) from the spec, using each one's `summary` and `description`, and [approving the plan](planner.md#approval) renders it with the same trust check, defaults and commit message. Files that are already there stay. Unlike in the creation job, the commands aren't run first.

## The contract check

```sh
spool templates check <source> [--ref REF]
```

Generates the template into a temp folder (project name: the template's `name`), runs `git init` and stages the files (no commit, so no identity is needed), then runs the declared `install`, `lint` and `test` as [gates](gates.md), with the default timeouts, and then the [notes check](integration.md#notes-files) a merge runs (`notes_problems`), so a freshly generated project is known to pass it before any ticket runs. It prints the log folder, the source, each gate like `spool gates run` (and the failures' excerpts), each notes problem as `notes: <problem>`, and `template '<name>' passes its contract (<seconds> s)`. Exit 0 only when all three gates and the notes check pass. The temp folder is removed afterwards; the logs stay.

The optional commands are checked only when declared, after the gates pass: `smoke` runs as the [smoke gate](gates.md#smoke) and must pass; `format` must exit 0, then `format_check`; `start` is run with a free port as its last argument (`just start 54321`), so a busy port 8000 can't fail it, and must still be running after 5 seconds; its process group is then stopped. If it exits early and that port is now held by another program, the check says so instead of blaming the template. Failures print as `error: <problem>`, for example `error: template 'x': commands.start exited after 1.2s; it must keep running`, and the template fails its contract. A template that declares none of them still passes.

The built-in templates are checked in SpoolHQ's CI on Linux, macOS and Windows by the Template smoke workflow (`daemon/tests/templates/`).

## Writing a template

1. A Copier template folder (or git repository) with a `copier.yml`. Use `_templates_suffix: .jinja` so only `*.jinja` files are rendered and everything else (TSX, GitHub workflows with `${{ }}`) is copied as is.
2. Declare a `project_name` question with a default; SpoolHQ answers it. Every other question must have a default, since nothing is asked.
3. Add `{{_copier_conf.answers_file}}.jinja` containing `{{ _copier_answers|to_nice_yaml -}}`, so the answers file is written.
4. Set `_exclude` to keep `spoolhq-template.yaml` out of the project. `_exclude` replaces Copier's defaults, so repeat them (`copier.yml`, `~*`, `*.py[co]`, `__pycache__`, `.git`, `.DS_Store`).
5. No `_tasks`, `_migrations` or `_jinja_extensions`. Lockfiles belong in the template, so `install` can run locked.
6. Start the [notes layout](#the-notes-layout): `PROGRESS.md` with the empty markers, `docs/progress/.gitkeep`, a `DECISIONS.md` index header, `docs/decisions/.gitkeep`, and a `CLAUDE.md` with rules only.
7. Write `spoolhq-template.yaml`. Make the description say what exists and where new work goes: the planner treats the template's setup as done.
8. Run `spool templates check <folder>` until it passes.

## The notes layout

A generated project starts in the split layout SpoolHQ writes at each merge ([notes files](integration.md#notes-files)), so its first merge has nothing to convert:

- `PROGRESS.md`: a `# Progress` title, a short `## What exists` summary for people to keep up to date, then the empty `<!-- spoolhq:recent:start -->` and `<!-- spoolhq:recent:end -->` markers SpoolHQ puts each ticket's summary of at most 80 words between (the five newest; the oldest is deleted, never archived).
- `docs/progress/.gitkeep`, so the folder for each ticket's full note (`docs/progress/T<NN>.md`) exists before the first merge. There is no `docs/progress-archive.md`.
- `DECISIONS.md`: the index header (what the index is and that SpoolHQ adds the lines), no entries. Keep lines in it from starting with `N. `, `- ` or `* `, or SpoolHQ takes the file for the repo's own and keeps its notes in `docs/spoolhq/`.
- `docs/decisions/.gitkeep`, so the folder exists before the first decision.
- `CLAUDE.md`: rules only. It says progress and decisions go in the run note, never into the notes files, that a ticket's full note ends up in `docs/progress/T<NN>.md` and its 80-word summary in `PROGRESS.md`, and that nothing is archived.
- `project.yaml` (written by SpoolHQ, not the template) lists every setting with its default, including `notes.decision_areas`, `gates.max_file_lines` and, from the contract, `gates.coverage_report` and `gates.coverage_floor`.

A template keeps its own line check if it has one; SpoolHQ's built-in [file-size gate](gates.md#file-size) runs in every project anyway.

A built-in template also goes in `daemon/src/spoolhq/templates/<name>/`; that folder is excluded from SpoolHQ's own ruff and mypy (it has its own lint setup).

## `fastapi-react`

The first built-in: a FastAPI backend (`backend/`: SQLAlchemy 2 on SQLite, its database in `SPOOLHQ_DATA_DIR/app.db` when that is set, over `APP_DATABASE_URL`, else `backend/app.db`, Alembic, pytest with an 80% coverage floor writing `backend/coverage.xml` (git-ignored; set as `gates.coverage_report`, with `gates.coverage_floor: 80`), ruff with `S` and `PLW1514` (preview limited to that named rule, as in SpoolHQ), mypy strict, `app/api` on top of `app/services/<domain>` on top of `app/core`, enforced by import-linter) and a React frontend (`frontend/`: Vite, strict TypeScript, Vitest and Testing Library, ESLint and Prettier, Feature-Sliced Design enforced by eslint-plugin-boundaries), with an example `items` domain through every layer, a justfile (`install`, `dev`, `start`, `lint` with a 500-line check on `backend/app`, `backend/migrations` and `frontend/src`, tests exempt, `format` and `format-check`, ruff format and Prettier over both packages, `test`, `smoke`), GitHub Actions CI, and the [notes layout](#the-notes-layout). The generated project's `README.md` describes its structure. Every dependency is pinned, in `backend/pyproject.toml` and `uv.lock` and in `frontend/package.json` and `pnpm-lock.yaml`.

### Its smoke recipe

`just smoke` (declared as `commands.smoke`; `just start` is `commands.start`) checks the product, not the code. `frontend/scripts/smoke.js` runs it, in order:

1. Starts the API with `just start <port>` (migrations, then uvicorn without reload) on a free port and a fresh database, `.smoke/smoke.db` (under a gate, `app.db` in `SPOOLHQ_DATA_DIR` instead), and waits up to 60 s for `GET /api/health`.
2. Seeds one item through `POST /api/items`, then checks it comes back from `GET /api/items` and `GET /api/items/{id}`. No sample files, no fixtures written to the database.
3. Builds the frontend with Vite, serves the build (`vite preview`, proxying `/api`) and loads `/` in headless Chromium (Playwright, pinned in `frontend/package.json`; `just install` downloads the browser).
4. Fails unless the page's `main` shows the seeded item, with no uncaught exception and nothing written to `console.error`.
5. Under a gate that asks for them ([pages and the app shell](gates.md#pages-and-the-app-shell)), opens each page in `SPOOLHQ_UI_PAGES` in the same browser and writes the report (`frontend/scripts/smoke-report.js`). A page that can't be opened is reported and the next one still opens; an uncaught exception or `console.error` on any of them fails the check after the last page. By hand, without the variables, this step does nothing.

A route with a parameter, such as `/items/:id`, needs an entry in `frontend/scripts/smoke-pages.js`: the screen's id and a function that gets the seeded item and returns the path. Without one the page is reported as not opened.

It exits 1 at the first failure and prints one block: the step, the URL or endpoint, the error, the first browser error (a production React build hides a render error behind error #520, so the error's cause is logged too), a screenshot path on a render failure and the backend log's last 20 lines. Everything it writes goes to `.smoke/` (git-ignored): the database, `backend.log` and `failure.png`. It stops what it started on success, failure, its own timeout and SIGINT, SIGTERM or SIGHUP: on POSIX the API runs in its own process group, which it signals; on Windows it runs `taskkill /T /F` on the API's tree. A fresh project takes a few seconds. `daemon/tests/templates/test_fastapi_react_smoke.py` (opt-in, `SPOOLHQ_TEMPLATE_SMOKE=1`) checks each failure, the cleanup and a clean `git status`, and `test_fastapi_react_pages.py` the page report; the `Template smoke` workflow runs it on Linux, macOS and Windows.
