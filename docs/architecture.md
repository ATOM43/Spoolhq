# Architecture

SpoolHQ has two code bases: the Python daemon (`daemon/`, package `spoolhq`), which does the work, and the desktop app (`desktop/`), a Tauri shell around a React UI that talks to the daemon over HTTP on 127.0.0.1. Both have a fixed layout with import rules that `just lint` enforces, so a misplaced import fails CI instead of slipping through review.

## Backend: `daemon/src/spoolhq/`

```text
spoolhq/
  __init__.py   # __version__
  __main__.py   # python -m spoolhq
  core/         # config, auth (token), logs — shared by everything
  api/
    app.py          # create_app, middleware wiring, the OpenAPI hook
    security.py     # Host check + token middleware, 1 MB body cap (7 MB for a reference image)
    errors.py       # the {"error": {...}} format and service error mapping
    params.py       # path patterns (project names, ticket ids), If-Match
    routers/        # one file per resource: projects.py, tickets.py, runs.py, events.py (WebSocket), ...
    schemas/        # Pydantic request/response models
  services/     # domain logic, one package per domain:
                # projects, tickets, scheduler, runs, git, github, agents, context,
                # gates, review, planner, templates, codegraph, runloop, tracker, secrets,
                # uispec, audit
  cli/          # Typer commands (main.py) + API client (client.py)
  templates/    # built-in project templates (package data, not Python modules)
```

### Layer rules

```text
cli    api        thin entry points: validate input, call a service, return the result
   \   /
 services         domain logic; no FastAPI, Starlette, Typer or uvicorn
    |
  core            settings, token, logging; imports nothing above it
```

- `api/` and `cli/` are thin: validate input, call a service, return the result. `cli` may import `api` (to serve it); `api` never imports `cli`.
- `services/` never import FastAPI, Starlette or Typer (or uvicorn), and never import `api` or `cli`.
- `core/` imports nothing from `api/`, `cli/` or `services/`.

[import-linter](https://import-linter.readthedocs.io/) checks these as contracts in `daemon/pyproject.toml` (`[tool.importlinter]`); `just lint` runs `lint-imports`.

### Where new backend code goes

| You are adding… | Put it in |
| --- | --- |
| A new HTTP endpoint | `api/routers/<resource>.py`, included in `api/app.py`; its models in `api/schemas/<resource>.py` |
| The logic behind it | `services/<domain>/` — the router only calls it |
| A new `spool` command | `cli/main.py` (or a module under `cli/`), calling a service or the API client |
| A setting, path or other shared helper | `core/` |
| A new domain | a new package under `services/` with a docstring saying what it owns |

New routes are token-protected by default (`api/security.py`); add a route to `PUBLIC_ROUTES` only if it must work without the token. Routers wrap service calls in `errors.service_errors()` and raise `errors.ApiError`, so every error has the one format in [api.md](api.md#errors); path parameters use the patterns in `params.py`.

## API

The daemon's REST API and event WebSocket are described in [api.md](api.md): the endpoints, the error format, ETags with `If-Match`, the paged run history, and the WebSocket's auth, replay and threading rule. The routers are thin; the logic behind them is in the services: ETag-guarded writes in `services/projects/files.py` (`write_if_match`), whole-ticket edits under the transition table in `services/scheduler/transitions.py` (`edit_ticket`), run history and a run's stored events in `services/runs/history.py` (`page_runs`, `page_events`), unblocking in `services/runloop/approval.py` (`unblock`) and the secrets' status and keychain writes in `services/secrets/`. The WebSocket (`api/routers/events.py`) subscribes to the workspace's `EventBus`; `scripts/dump_openapi.py` and `just gen-api` produce the desktop app's typed client.

## Projects

A project is one workspace folder plus the git repository it works on. Workspaces live in `~/spoolhq-projects/` (the `projects_dir` setting: `config.toml` or `SPOOLHQ_PROJECTS_DIR`), one folder per project, named after the project's slug:

```text
~/spoolhq-projects/<name>/
  project.yaml   # settings: repo, branch, stack commands, agents, limits, merge policy, remote, tracker
  CONTEXT.md     # the spec the planner reads
  UI.md          # the plan's UI spec, written before the planner runs; approval commits it to docs/ui
  TEMPLATE.md    # the applied template's description (spool init --template only)
  tickets/       # one markdown file per ticket: <id>-<slug>.md
  features/      # one brief per feature: F01-<slug>.md
  bugs/          # one report per bug: B01-<slug>.md
  runs/          # one folder per attempt: runs/<ticket>/<NNN>/ (transcript, gates, diff, review)
  .spoolhq/
    state.db     # run log: runs, attempts, append-only events (SQLite)
```

**The plan and the run data are two questions.** The plan is `project.yaml`, `CONTEXT.md`, `tickets/`, `features/` and `bugs/`; everything else in the folder is run data, which only this machine needs. Code asks `services/projects` for one of them: `run_data_dir(name, projects_dir)`, or `open_plan` / `plan_in` for a `Plan`, which hands out the settings, the spec and the tickets' texts and says where they are. Only `services/tickets` opens ticket files. `scripts/check_plan_access.py`, run by `just lint`, keeps it so.

A plan usually lies in the workspace, as above. With `plan: repository` (see [project-yaml.md](project-yaml.md#a-plan-in-the-repository-two-files)) the shared settings, the spec and the approved tickets are read from `.spoolhq/` in the last commit of the default branch (`services/projects/committed.py`): one git call finds the commit, and what was read is cached per commit. Which of those tickets are done comes from the repository's tags and progress notes, with one more git call; any other status is in the workspace, in `.spoolhq/ticket-state.json`; `list_tickets`, `load_ticket` and `save_ticket` put the two together, so no other code knows where the plan is.

Everything that changes such a plan calls `change_plan` in `services/projects/change.py`: it works the change out for the branch's newest commit, reads the result back and commits it with `services/git`. Approving puts its parts together in `services/planner/approval_commit.py`.

Moving a plan from one place to the other is `services/moving/`: the steps of each direction in `into.py` and `back.py`, the workspace's files in `files.py`, the proof of done tickets in `proof.py`, and `project.yaml` cut in two and joined in `services/projects/cut.py`. `services/runloop/moving.py` keeps the daemon from starting anything meanwhile.

Code that runs something of a project, or starts an agent for it, gets its settings from `settings_to_run`, never from `load_project`: it refuses while the commands of a plan in the repository aren't [confirmed](project-yaml.md#confirming-the-commands) (`services/projects/confirmed.py`).

`spool init <name> --repo <path>` creates it, or [opens](project-yaml.md#opening-a-repository-that-has-a-plan) a repository that has a plan; `spool project validate <name>` checks it and `spool project confirm <name>` confirms its commands. The `project.yaml` format and its error messages are in [project-yaml.md](project-yaml.md).

`spool project delete <name>` and the app (the project's card on Home, or its Settings tab) delete a project: its worktrees and the branches marked as SpoolHQ's, its run log, its workspace and its gate cache. The repository stays unless the user asks for it too. The workspace is renamed to `.<name>.<8 hex>.deleted` first, so a deletion cut short is no longer a project, and the daemon's next start finishes it. The rules are in [api.md](api.md#deleting-a-project); the code is `services/deletion/`, and `services/runloop/deleting.py` keeps work from starting meanwhile.

**Code-facing notes live in the repository, not the workspace.** `PROGRESS.md`, `DECISIONS.md` and `CLAUDE.md` sit next to the code because agents read them with the code, and they travel with the repo. In a repo that already has notes files of its own, SpoolHQ keeps its notes in `docs/spoolhq/` instead ([notes files](integration.md#notes-files)). `spool init` never writes into the repository; it only says which of these files are missing.

The code is `services/projects/` (the model in `model.py`, YAML handling in `yaml_io.py`, the workspace in `workspace.py`, the plan in `plan.py`, settings from two files in `two_files.py`), with read-only repository checks in `services/git/`. Nothing outside `services/projects/` reads or writes YAML: callers use `load_project`, `save_project` and `init_project`. Because these are local file operations, the `spool init` and `spool project validate` commands call the service directly instead of going through the daemon.

## Tickets

Each ticket is a markdown file in the workspace's `tickets/` folder: YAML frontmatter (id, title, phase, dependencies, status, estimate, ...) and a free-form body with a `## Done when` checklist. The format, its error messages and the round-trip guarantee are in [ticket-format.md](ticket-format.md).

The code is `services/tickets/`: the frontmatter model in `model.py`, splitting and changed-keys-only frontmatter updates in `document.py`, the Done-when parser in `checklist.py`, `list_tickets` / `load_ticket` / `save_ticket` in `store.py` and the editor session in `editor.py`. It reuses `format_errors` and `write_atomic` from `services/projects/`. `spool tickets list|show|edit` (in `cli/tickets.py`) call the service directly, like the project commands.

## Scheduler

The scheduler works on the plan as a whole: it checks the dependency graph (unknown dependencies, cycles, duplicate ids), owns the table of allowed status changes, picks the ticket that runs next and explains why none can, and computes remaining hours and the critical path. The rules are in [scheduler.md](scheduler.md).

The code is `services/scheduler/`: plan validation in `graph.py`, `next_ready` / `explain_idle` / `waiting_on` in `schedule.py`, the transition table and `apply_transition` in `transitions.py`, and the progress figures in `progress.py`. It is pure logic over a list of tickets; only `apply_transition` touches files, through the tickets store. `spool plan check|next|summary` (in `cli/plan.py`) and `spool tickets set-status` call it directly.

## Runs

The run log records every run (one execution of the loop for one ticket), every attempt inside it (one implementer pass with its gates and review) and an append-only stream of events, in the workspace's `.spoolhq/state.db`; each attempt's files sit in `runs/<ticket>/<NNN>/`. An in-process event bus per workspace fans committed events out to subscribers (the WebSocket in T19), and at startup the daemon marks runs a stopped daemon left active as `interrupted`. The rules, the schema and the bus's lag-and-resync contract are in [runs.md](runs.md).

The code is `services/runs/`: the SQLite connection and migrations in `db.py`, `RunLog` in `log.py`, the stored columns, rows and event payloads in `rows.py`, statuses and records in `model.py`, attempt files in `files.py`, `EventBus` in `bus.py`, `recover_interrupted` in `recovery.py`, and `RunRegistry` (one `RunLog` and `EventBus` per workspace) in `registry.py`. The API's lifespan (`api/app.py`) opens the registry, which runs recovery, and closes it on shutdown; `spool serve` first takes the single-instance lock in `core/daemon_lock.py`, so recovery never runs beside another live daemon. `spool runs list|show` (in `cli/runs.py`) read `state.db` directly and read-only, like the other local commands.

## Git

Each run of a ticket works in its own git worktree, `~/.spoolhq/worktrees/<project>/<ticket_id>`, on the branch `feat/<ticket_id>-<slug>` made from the local default branch. SpoolHQ marks the branches it creates (`git config branch.<branch>.spoolhq <run_id>`) and only ever deletes marked ones; it refuses to start from a repository with uncommitted changes or a rebase or merge in progress, tears a worktree down when its run ends unless the run is kept for inspection, and at startup removes what a stopped daemon left behind. The rules, the slug and the recovery steps are in [git.md](git.md).

The code is `services/git/`: `run_git` and `GitError` in `runner.py` (every git call goes through it, as an argument list), `slugify` / `branch_name` in `naming.py`, the read-only repository checks in `repo.py` (also used by `project.yaml` validation), `WorktreeManager` in `worktrees.py` and `recover_worktrees` in `recovery.py`. It imports no other service package, which an import-linter contract checks: the startup wiring in `api/worktrees.py` loads each `project.yaml`, builds the "keep this ticket's worktree" rule from the workspace's `RunLog` and passes it in. `spool worktrees list` (in `cli/worktrees.py`) calls the service directly and only reads.

The ticket id pattern, `check_ticket_id` and the id sort key `id_key` live in `core/ids.py`, because `services/tickets`, `services/git`, `services/runs` and `services/scheduler` all need them. The read-only git commands the implementer's prompt names live in `core/agent_policy.py`, and so does the environment allowlist (`allowed_env`), shared by `services/agents` (the `claude` process) and `services/gates` (the gate commands). The YAML round-trip setup and `to_plain` are in `services/projects/yaml_io.py`, used for both `project.yaml` and ticket frontmatter.

## Agents

A coding agent implements a ticket in its worktree through one interface, `AgentRunner`: `detect()` says whether a backend is installed, logged in and able to enforce the policy, and `run(prompt, policy, budget, …)` streams normalised events to callbacks and returns a `RunResult` with an outcome (`completed`, `max_turns`, `budget_exhausted`, `usage_limited`, `timed_out`, `cancelled`, `error`). The first backend, `claude-code-cli`, drives the user's own `claude` CLI. The policy (the agent may edit only its worktree and run commands only inside the sandbox, where git is read-only) is enforced by Claude Code in four layers: restricted mode, a tool list, the OS sandbox with no network, and a scrubbed environment; SpoolHQ builds that configuration and stops the run if Claude Code's `init` shows it didn't take effect. The rules are in [agents.md](agents.md).

The code is `services/agents/`: `AgentPolicy`, `Budget`, the events and `RunResult` in `model.py`, the `AgentRunner` protocol in `runner.py`, the pure `ClaudeStreamParser` in `claude_stream.py`, the command line, settings, environment and worktree check in `claude_config.py`, `ClaudeCliRunner` (detection) in `claude_cli.py`, the process handling shared by both CLI adapters in `process.py`, the Codex CLI adapter in `codex_cli.py` (detection, refusals), `codex_config.py` (command line, permission profile, environment, policy parts) and `codex_stream.py` (the pure `CodexStreamParser`), the Claude Agent SDK adapter in `agent_sdk.py` (API key, `PreToolUse` policy hook, `AgentSdkRunner`) and `agent_sdk_stream.py` (its own SDK `Transport` and the async run), the custom-endpoint token in `endpoint.py`, `FakeRunner` (replays recorded transcripts for tests) in `fake.py` and the registry with `available_runners` in `backends.py`. It imports no other service package, which an import-linter contract checks; the run loop passes in the worktree path and `project.yaml`'s commands. `spool agents` (in `cli/agents.py`) lists the backends, and whether Graphify is found.

The code map is `services/codegraph/`: the table of SpoolHQ's own Graphify programs in `program.py`, getting one in `download.py`, its sandbox in `sandbox.py`, running it (offline, argument lists, a timeout) in `tool.py`, why there is no map in `errors.py`, the per-project cache with its lock and atomic save in `cache.py`, which file imports which in `imports.py`, and the part of the report a prompt keeps in `report.py`. It imports no other service package (an import-linter contract checks this); `services/runloop/prompting.py` calls it for the implementer, the reviewer and the planner, and the context pack trims it. The rules are in [codegraph.md](codegraph.md).

## Context

The implementer agent starts from one prompt, built by `build_implementer_prompt(ContextInputs)`: the rules and commands, on a retry what went wrong last time (failing tests, gate output, review notes, conflicts, a user note), the ticket, and as much of the repository's `CLAUDE.md`, the workspace's `CONTEXT.md` and the repository's `PROGRESS.md` and `DECISIONS.md` as fits in `context.max_chars` (default 120,000 characters). Every untrusted value is a variable in a sandboxed Jinja2 template, never template source, and sits in its own tag block whose closing tag is escaped inside it. The agent hands back a run note (its progress entry and decisions) in its final message, which integration writes to the notes files. The rules are in [context.md](context.md).

The code is `services/context/`: the frozen input values in `model.py`, the trimming rules in `budget.py`, the sandboxed loading and rendering (`build_implementer_prompt`, `render_template`) in `render.py`, and the default template in `prompts/implementer.md.j2` (package data, loaded with `importlib.resources`). A project can override the template in `<workspace>/prompts/`. It imports no other service package but `services/notes`, which an import-linter contract checks. The run note the agent hands back is read, and the notes files written and checked, by `services/notes/` (`home.py`, `note.py`, `write.py`, `check.py`; no other service imported); see [integration.md](integration.md#notes-files). `spool prompt show` (in `cli/prompt.py`) builds the inputs from the ticket store and `project.yaml` and prints the prompt.

## Gates

A ticket's work must pass the project's `install`, `lint` and `test` commands. `run_gates(worktree, commands, timeouts, log_dir, sandbox=…)` runs them in that order (install failing skips the rest; lint failing doesn't stop test) without a shell: each command is split with `shlex` and its program found on the scrubbed `PATH`, and shell syntax in `project.yaml`'s `commands` is a validation error. Gates get the agent's environment allowlist without secrets, plus `CI=1` and no-colour settings, and a timeout (`gates.timeouts`) that stops the whole process tree. Each gate's output streams to a log capped at 20 MB, and the result carries an excerpt of at most 8,000 characters that keeps the first failure, and the failing test names. `check_done_when` maps "Done when" items like `` `just test` passes `` to the configured gate and never runs any other command. On Linux they run under bubblewrap, never without saying so. The rules are in [gates.md](gates.md).

The code is `services/gates/`: the results (`GateResult`, `GateRun`, `DoneWhenCheck`) in `model.py`, splitting, validation and the environment in `command.py`, `run_process` in `process.py`, the pure output rules (cleaning, first failure, excerpt, failing tests) in `output.py`, and `run_gates` / `check_done_when` in `runner.py`. It imports no other service package, which an import-linter contract checks; `services/projects` uses its `check_gate_command` to validate `project.yaml`. `spool gates run` (in `cli/gates.py`) runs the gates in a folder and prints the results; the run loop runs them after each implementer attempt.

## Review

After the gates pass, a second, independent agent checks the committed diff against the ticket's "Done when" items and scope. `review(inputs, runner, …)` runs it with a read-only policy (`Read`, `Glob`, `Grep`; no Bash, Edit or Write) in the worktree, a fresh process each time, and never gets the implementer's transcript, summary or progress note (`ReviewInputs` has no field for them). The reviewer ends with a `<review>` JSON block: a result with file evidence per item, scope findings, and problems with the rest of the product. SpoolHQ validates it, makes a result without evidence in the change `not_checked`, and computes the verdict in code; items the gates checked take the gates' answer; invalid output is retried once and then becomes `needs_human`; run outcomes other than `completed` are passed through. The rules are in [review.md](review.md).

The code is `services/review/`: `ReviewInputs`, `ItemVerdict` and `ReviewResult` in `model.py`, `parse_review`, `check_review` and `compute_verdict` in `verdict.py`, `trim_diff` (400,000 characters) in `diff.py` and `review()` in `reviewer.py`; the prompt is `services/context/prompts/reviewer.md.j2`, overridable in `<workspace>/prompts/`. It imports only `services.agents`, `services.context` and `services.notes`, which an import-linter contract checks. `spool review` (in `cli/review.py`) builds the inputs from the ticket store and `git diff <base>...HEAD` and runs the real reviewer.

## Planner

The planner turns the workspace's `CONTEXT.md` into draft tickets. `generate_plan(project, runner, …)` runs a read-only agent (`Read`, `Glob`, `Grep`, the reviewer's policy) in the project's repository with the spec, an optional template description and the tickets that must be kept; its `<plan>` JSON block is validated in code (schema, ids, the ticket store, the scheduler's plan validation), retried once with the errors, and written as `draft` ticket files, all or nothing. `<workspace>/.spoolhq/plan.json` records each draft's SHA-256, so a re-plan keeps the drafts you edited and replaces only the unedited ones. `approve_plan` moves every draft to `ready` in one step; nothing runs before that. The rules are in [planner.md](planner.md).

The code is `services/planner/`: the plan schema in `model.py`, parsing and checking in `validate.py`, the prompt in `prompt.py` (template `services/context/prompts/planner.md.j2`, overridable in `<workspace>/prompts/`), draft files, hashes and approval in `store.py`, `generate_plan` in `planner.py` and `draft_tickets` (drafting tickets from a request, no files written) in `draft.py`. `describe_project` (what an existing project does, T141) is in `describe.py`, and `asking.py` has what it shares with `draft.py`: one question, asked again when the answer can't be read. It may import `services.agents`, `services.context`, `services.projects`, `services.scheduler` and `services.tickets` (an import-linter contract forbids review, runs and tracker). `spool plan generate|show|approve` (in `cli/plan.py`) call it directly; for the API, `PlanJobs` (`services/runloop/planning.py`) runs it on a daemon worker thread and records a run of kind `plan` in the run log, and `api/routers/plan.py` exposes generate (202) and approve; `DraftJobs` (`services/runloop/drafting.py`) runs `draft_tickets` as a job recorded as a `draft` run, `api/routers/drafts.py` exposes it, `DescribeJobs` (`services/runloop/describing.py`) and `api/routers/context.py` do the same for a description, and the batch save is `create_tickets` in `services/scheduler/create.py`. `slugify` lives in `core/ids.py`, since both branch names and draft file names use it.

The UI spec is `services/uispec/`: the parsed spec, the limits and the problem codes in `model.py`, cutting the text into sections in `scan.py`, `parse_ui_spec` in `parse.py`, `select`, `shared_text` and `check_references` in `select.py`, `check_sources` and `check_routes` in `claims.py`, `compare_specs` in `compare.py`, and `split_spec` and `join_spec` in `files.py`. It is pure text in, text out, and imports no other service package (an import-linter contract checks this). The user's reference images are `services/planner/ui_images.py`, and the text the app edits is `services/runloop/ui_text.py`. The design run (`services/planner/ui_spec.py`) and `ensure_ui_spec` (`services/runloop/ui_spec.py`), which keeps the draft `UI.md`, call it; `services/planner/ui_before.py` keeps what a feature's run replaces, and both planning paths call `ensure_ui_spec` before `generate_plan`. Approval (`services/planner/approval.py`) commits it through `services/planner/ui_commit.py`. The format is in [ui-spec.md](ui-spec.md).

## Templates

`spool init <name> --repo <new folder> --template <source>` generates a repository from a template before creating the workspace, so the planner starts at the real work. A template is a Copier template with a `spoolhq-template.yaml` contract (name, a description for the planner, the `install`/`lint`/`test` commands); sources are built-in names (package data in `spoolhq/templates/<name>/`), local folders or git URLs. Templates get no trust: Copier runs without `unsafe` and with empty settings, and tasks, migrations and Jinja extensions are refused. The first commit goes through the integration commit helper; any failure removes what was generated. `spool templates check` generates a template into a temp folder and runs its gates. The rules are in [templates.md](templates.md).

The code is `services/templates/`: the contract in `contract.py`, sources (and the git clone that resolves a ref) in `sources.py`, rendering, the trust check and `git init` in `generate.py`, and `check_template` in `check.py`. It may import `services.projects` (the workspace, `TEMPLATE.md`), `services.gates` (command validation, `run_gates`) and `services.git` (`run_git`, the commit helper); an import-linter contract forbids the rest. The planner reads `TEMPLATE.md` through `services.projects.template_description`, so it doesn't import this package. `spool templates list|check` (in `cli/templates.py`) call it directly.

Choosing an empty project's stack is `services/stack/`: when it applies, the stored choice and the settings it leads to in `choice.py`, the agent in `choose.py`, a stack without a template in `new_stack.py`, what existing code is built with in `existing.py` and the packages it lacks in `packages.py`, asking the agent for either in `asking.py`, putting either in place with a rollback in `apply.py`, and `setup.json` in `setup.py`. It may import `services.agents`, `services.context`, `services.gates`, `services.git`, `services.projects` and `services.templates`; both planning paths call `ensure_stack`, and `approve_plan` calls `apply_stack` ([planner](planner.md#choosing-the-stack)).

The audit is `services/audit/`: code measures a commit, then the planner's agent reads its worst files ([audit.md](audit.md#the-job)). It may import `services.agents`, `services.codegraph`, `services.gates`, `services.git`, `services.planner` and `services.projects`, and none of them imports it. `AuditJobs` (`services/runloop/auditing.py`) runs it on a worker thread, `api/routers/audit.py` and `cli/audit.py` expose it.

Project creation is `services/creation/`: the request model, the path and template checks and the merge presets in `request.py`, the steps, the rollback and the existing repo's temporary checks worktree in `job.py`, the in-memory job registry (`CreationJobs`, one thread per job, kept an hour) in `jobs.py`, `look_at` (`POST /api/repos/inspect`, `api/routers/repos.py`) in `folder.py`, and what a repo with code already has in `inspect.py`. Its last step uses `services.moving`, which brings `services.runs`, `services.scheduler`, `services.tickets` and `services.context`; an import-linter contract forbids the planner, the review and the tracker. `POST /api/projects` and `/api/jobs` (`api/routers/projects.py`, `api/routers/jobs.py`) and `spool init` (in `cli/main.py`, which runs the same steps in the foreground) call it; see [api.md](api.md#creating-a-project).

## Run loop

The run loop takes one ready ticket through worktree → implementer → commit → gates → reviewer, with gate and review retries (counted from the run's attempt rows), and hands an approved (or `needs_human`) attempt to an `Integrator` (`Delivery`: one squash commit on the local default branch or GitHub, see [integration.md](integration.md) and [github.md](github.md)), which asks the [merge policy](merge-policy.md) whether a person must decide first, or blocks the ticket. The daemon owns it: each project's active run executes in a worker thread, one run per project (the loop's record plus `<workspace>/.spoolhq/run.lock`), so a run survives the terminal that started it. Usage limits pause the run and a timer resumes it after the reset; an interrupted run waits for `spool run resume` or `spool run discard`. The rules are in [run-loop.md](run-loop.md).

The code is `services/runloop/`: `RunContext`, `Ending` and the errors in `model.py`, the state machine as plain functions in `machine.py`, a worker's tickets in `worker.py`, how a ticket starts in `starting.py`, how a worker always ends in `finishing.py` and `standing.py` ([rules](run-loop.md#how-a-run-always-ends)), the files with conflicts in `conflicts.py`, the implementer's prompt inputs and the code map in `prompting.py`, the reviewer's inputs in `reviewing.py`, a ticket's part of the UI spec in `screens.py`, the product around a ticket and the problems a review found there in `product.py`, the block resolver in `resolver.py`, `resolver_answer.py` (pure) and `resolutions.py`, the implementer's live transcript as run events in `transcript.py` (`Recorder`; `step` events come from `RunContext.step`), an attempt's stored gates, review and diff reshaped as typed reports in `artifacts.py`, `RunLoop` in `loop.py`, its worker thread in `worker.py`, the unblock queue in `queue.py`, the "Done when" items as the app shows them in `judged.py`, `Integrator` and `HoldForIntegration` (a test seam) in `integrator.py`, `LocalIntegrator` and integration recovery in `integration.py`, the merge policy in `policy.py` (pure; its diff statistics in `services/git/diffstat.py`, new dependencies in `dependencies.py`) and its wiring, the built-in gates and the merge event that carries the coverage in `quality.py` (the ticket's changes from `guards.py`), `approve` and `reject` in `approval.py` (its git mechanics in `services/git/integrate.py`, its journal in `services/runs/journal.py`), the lock in `lock.py`, `ResumeTimer` in `resume.py`, network outages in `outage.py` and `pausing.py`, and how an agent's early end is recorded in `stopping.py`. It is the one service that imports the others; no service imports it (an import-linter contract checks both). The daemon builds the `RunLoop` in its lifespan (`api/app.py`, `app.state.runloop`); `api/routers/runs.py` exposes start, pause, resume, cancel, approve (alias integrate), reject, discard and the current run, and `spool run` (in `cli/run.py`) calls those endpoints and follows the run.

## Frontend: `desktop/src/` (Feature-Sliced Design)

```text
src/
  app/        # entry (main.tsx), providers (TanStack Query), router, global styles
  pages/      # one slice per route: home/, project/ (header, run controls, tabs)
  widgets/    # self-contained screen blocks: top-bar/, daemon-down-panel/,
              # spec-editor/ (Spec tab: Task and UI; autosave, conflict bar, preview, Generate plan or New work, reference images)
              # run-view/ (Run tab: header, steps, live transcript, result panel, Gates/Review/Diff, replay), run-history/ (past runs)
  features/   # user actions and behaviours: daemon-status/ (polling + retry),
              # settings/ (Settings dialog, default agents, why a project's agents can't start),
              # agent-note/ (unblock one or several, request changes), project-create/ (Open project dialog),
              # new-work/ (the New work dialog, a feature's brief, discarding it)
  entities/   # domain models and their query hooks: daemon/, project/, ticket/, run/, agent/, feature/, plan/
  shared/     # no domain knowledge: api/ (typed client, event stream, query keys),
              # ui/ (Button, ReasonButton, ConfirmDialog, Markdown, Dialog, Field, Tabs, ...),
              # lib/, config/, styles/ (design tokens)
```

Inside a slice, code is grouped by segment: `ui/` for components, `model/` for state and logic, and `index.ts` for the slice's public API. `shared/` has segments only (`shared/api`, `shared/ui`, …), each with its own `index.ts`.

### Layer rules

- **Public API only.** Each slice (and each `shared/` segment) exports what others may use from its `index.ts`. Nothing imports a slice's internals (`@/features/daemon-status/model/...` is an error).
- **Downward only.** A layer imports only from layers below it: app → pages → widgets → features → entities → shared.
- **No sideways imports.** Slices on the same layer never import each other (`features/settings` cannot import `features/daemon-status`). If two slices need the same thing, move it down a layer.
- **Imports use the `@/` alias** across slices (`@/shared/ui`); relative paths only inside a slice.
- **Tests sit next to the code they test** (`status.ts` and `status.test.ts`).

[eslint-plugin-boundaries](https://www.npmjs.com/package/eslint-plugin-boundaries) checks these rules (`desktop/eslint.config.js`); `just lint` runs ESLint.

### Where new frontend code goes

| You are adding… | Put it in |
| --- | --- |
| A new screen / route | `pages/<name>/`, registered in `app/router/routes.tsx` |
| A block reused across pages, or a large part of one page | `widgets/<name>/` |
| Something the user does (a button with its logic, a form, polling) | `features/<name>/` |
| Types and logic for a domain object (project, ticket, run) | `entities/<name>/` |
| A daemon endpoint call | `shared/api/`: the generated `api` client (`http.ts`), the event stream (`events.ts`) |
| A generic component (no domain knowledge) | `shared/ui/` |
| A constant or helper used everywhere | `shared/config/` or `shared/lib/` |
| A provider or global setup | `app/` |

The Rust side of the desktop app (`desktop/src-tauri/`) is small and not layered: `daemon.rs` holds the only HTTP the app does (`daemon_get` for the health check, `daemon_request` for every API call, both adding the token), `events.rs` the only WebSocket, `sidecar.rs` finds a running daemon or starts the bundled one at launch, `process.rs` keeps that daemon with its children (process group or Job Object), `quit.rs` holds the close, reopen and quit decisions as plain logic, and `tray.rs` wires them to the tray, the window and the native quit confirm ([packaging.md](packaging.md#closing-quitting-and-the-tray)).

### Data and live events

Daemon data lives in TanStack Query. Each entity has its query hooks (`useProjects`, `useTickets`, `useCurrentRun`, `useAgents`), keyed by `shared/api/keys.ts` so one place can invalidate another slice's data. Nothing polls except the daemon status check.

Run events take this path, so the token never enters the webview and the CSP stays `ipc:` only:

```text
daemon  WS /api/projects/{name}/events?since=<seq>
  │  auth message first, then one envelope per event
Rust    events.rs: events_subscribe(project, since, channel) → id
  │  tracks the last seq; on a drop or 4408 reconnects with since (0.5 s → 10 s);
  │  4401 / 4404 / 1008 stop it; events_unsubscribe(id) or closing the window closes it
  │  Tauri Channel (IPC)
webview shared/api/events.ts: subscribeEvents({ project, since }, onEvent) → unsubscribe
  │
        entities/project useProjectEvents(projects): run.*, integrate and policy events
        invalidate ["projects"] and the project's tickets; run, attempt, gate and review
        events its ["runs", name]; bursts are coalesced into one refetch per 250 ms
```

Home subscribes to every listed project, the project panel to its project. A first subscription starts after the `latest_seq` of the REST answer the screen was drawn from, so no stored history is replayed; an event written between that answer and the subscribe still arrives. The hook remembers each project's last `seq`, so a remount resumes after it. A past run's history is read with `GET …/runs/{id}` when it is opened.

### Untrusted text

Spec, ticket and agent text is untrusted. Markdown goes through `shared/ui` `Markdown` (react-markdown with `skipHtml` and its default URL transform, so raw HTML is dropped and `javascript:` links are emptied; links never navigate the webview). Everything else is rendered as React text. ESLint bans `dangerouslySetInnerHTML`. A disabled control is a `ReasonButton`: muted, with its reason in a CSS-only tooltip on hover and keyboard focus and as the button's accessible description.

## CI

Six GitHub Actions workflows in `.github/workflows/` run side by side on pushes and pull requests (DECISIONS 395–397, 751); `other-systems.yml` runs four of them on macOS and Windows every night, and `release.yml` makes releases (both below):

| Workflow | Runs on | Steps | Runs when these change |
| --- | --- | --- | --- |
| `lint.yml` | Linux | `just lint-daemon lint-desktop` | anything |
| `daemon.yml` | Linux on a push; macOS and Windows at night; all three on a pull request or tag | `just test-daemon` (pytest with xdist and coverage), failing on an [unlisted skip](testing.md#expected-skips) | `daemon/**`, `templates/**`, `shared/**` |
| `template.yml` | Linux on a push; macOS and Windows at night; all three on a pull request or tag | all of `daemon/tests/templates/` with the template's tools installed; no skips allowed | `templates/**`, the template, template-service and gates sources, `daemon/tests/templates/**`, the workflow |
| `frontend.yml` | Linux | `just test-desktop` (Vitest) | `desktop/**` except `desktop/src-tauri/**`, `shared/**` |
| `rust.yml` | Linux on a push; macOS and Windows at night; all three on a pull request or tag | `just sidecar-placeholder`, `just lint-rust test-rust`, then a debug `cargo build` | `desktop/src-tauri/**`, `rust-toolchain.toml` |
| `package.yml` | Linux on a push; macOS and Windows at night; all three on a pull request or tag | `just build-daemon` (the PyInstaller sidecar), then `scripts/smoke_sidecar.py` on it ([packaging.md](packaging.md)) | `daemon/**`, the two sidecar scripts, the workflow; `v*` tags |

`other-systems.yml` ("Other systems") calls `daemon.yml`, `rust.yml`, `package.yml` and `template.yml` side by side on macOS and Windows, without path filters or secrets. It runs at 02:17 UTC if `main` has changed since its last finished run, green or red (a cancelled one doesn't count), and by hand with `just ci-others`, which always runs everything. The four choose their systems from the event, which a called workflow takes from its caller. The daemon tests start git about 100,000 times, which is most of their time on Windows, so that job puts git's own folder before its launcher on `PATH`; `--durations=50` in the log shows the slowest tests, and the job's limit is 70 minutes (DECISIONS 1095). A push therefore waits only for Linux; the code still has to support all three systems.

`release.yml` runs only on `v*` tags and by hand (`workflow_dispatch` with `dry_run`), never on normal pushes, which keep the fast debug build above. It checks the signing secrets and, for a tag, that the tag matches the app version (`scripts/release.py check-tag`); then on Linux, Windows, macOS arm64 (`macos-26`) and macOS x86_64 (`macos-26-intel`) it builds the real sidecar, the Tauri bundle and its signed update artifact, and checks the bundle (sidecar inside, smoke test against the bundled copy, the platform in its feed); a last job merges `latest.json` and makes a draft GitHub Release, or uploads workflow artifacts for a dry run. Only that job has `contents: write`. Details in [packaging.md](packaging.md#installers-and-updates).

`justfile`, `.github/workflows/**`, `scripts/**` and the three lockfiles run every workflow except `package.yml` and `template.yml`, so a docs-only push runs lint alone. Each workflow has a `concurrency` group per branch: a newer push cancels the older run. In the four called workflows the group is a fixed name plus the event and the ref (`daemon-${{ github.event_name }}-${{ github.ref }}`), never `github.workflow`: in a called workflow that is the caller's name, so the four would share a group and cancel each other. The event keeps a push from cancelling a nightly run. `other-systems.yml` has its own group and never cancels a run in progress. Caches: uv through `astral-sh/setup-uv`, the pnpm store through `actions/setup-node` (`cache: pnpm`), Rust's `target/` through `Swatinem/rust-cache`. `just` itself is the pinned `rust-just` wheel installed with `uv tool install`, tried three times in a `bash` loop because PyPI sometimes refuses a connection. Every action is pinned to a commit SHA with its version in a comment.
