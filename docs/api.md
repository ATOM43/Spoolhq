# Daemon API

The daemon listens on `127.0.0.1` only (port 8765 unless `port` says otherwise). Every `/api/*` route needs the token from `~/.spoolhq/token` as `Authorization: Bearer <token>`, except `GET /api/health`; the event WebSocket takes it in its first message instead ([below](#event-websocket)). A request with a foreign `Host` header gets 400, a body over 1 MB gets 413 (over 7 MB when adding a [reference image](#reference-images)).

The OpenAPI schema is at `/openapi.json` and `/docs` while the daemon runs. The desktop app's typed client is generated from it (see [TypeScript client](#typescript-client)).

## Endpoints

`{name}` is a project name (lowercase letters, digits and hyphens); `{id}` a ticket id, `T` and two or three digits. Both are checked by pattern before any route code runs (422 otherwise), so neither can become a path.

| Route | Does |
| --- | --- |
| `GET /api/health` | `{"status": "ok"}`, no token |
| `GET /api/version` | the daemon's version |
| `GET /api/projects` | each project: `name`, `done`/`total`/`draft` tickets, `remaining_h`, `run_state` (`running`, `paused`, `creating`, `cleanup_failed` or `idle`; see [A project being created](#a-project-being-created) and [Rollback](#rollback)), `needs_you` (tickets `awaiting_approval` or `blocked`), `latest_seq` (see [Starting from REST](#event-websocket)), `has_spec` (`CONTEXT.md` isn't blank or init's starter), `template` (null for an existing repo), `run` (the active, else latest run) and `run_step` (its latest phase), `last_activity` (the latest event's time), `usage` (`tokens` of attempts without a cost, `cost_usd` summed over those with one), and `settings_error` (`{file, field, message}`, the first problem of a `project.yaml` that doesn't load; the project is listed anyway) |
| `POST /api/projects` | start a [creation job](#creating-a-project), like `spool init`: 202 `{"job_id"}`, or 422 with the field before any job starts |
| `POST /api/repos/inspect` | `{path}`: what a [folder](#looking-at-a-folder) is, and what a repo in it already has, read without running anything; 422 with `field: "path"` for a path a creation would refuse |
| `GET /api/projects/{name}/plan/move?to=repository` (or `machine`) | what [moving the plan](project-yaml.md#moving-the-plan) there would do: the `files` of the commit, `tickets`, the `question` to ask, `problem` (why it can't be done now, or null), and `opened` when a move was cut short |
| `POST /api/projects/{name}/plan/move` | `{to}`: move the plan, or finish a move; 204, or 409 with the reason and the plan where it was |
| `POST /api/projects/{name}/plan/stayed/dismiss` | 204: `plan.stayed` is null from now on (see `GET /api/projects/{name}`) |
| `GET /api/projects/{name}/deletion` | what deleting the project would remove, and whether its repository may go; see [Deleting a project](#deleting-a-project) |
| `POST /api/projects/{name}/delete` | `{delete_repo, confirm_name}`: delete the project; answers what was `deleted` and what is `left` |
| `GET /api/jobs/{job_id}` | the creation job: `state` and its `steps`, plus `rollback` after a failure or cancel |
| `POST /api/jobs/{job_id}/cancel` | stop the job and roll back; answers when the rollback is done (at most 15 s) |
| `POST /api/jobs/{job_id}/dismiss` | 204: forget a job that ended, so the list stops showing what its rollback [left behind](#rollback); a running job stays |
| `POST /api/projects/{name}/commands/check`, `GET` the same, `POST …/commands/check/cancel` | start, read or stop a [check of the stack commands](#checking-the-stack-commands) on the last commit |
| `GET /api/projects/{name}/agents/models?backend=&base_url=` | model suggestions for a backend and where they came from: live from `base_url`'s models route, else the list shipped with the app; a dead endpoint is an empty list with a `reason` (T82) |
| `POST /api/projects/{name}/agents/test` | `{"backend", "model", "base_url", "effort"}`, `effort` null or left out for the model's default and a 422 for a level the backend lacks: one tiny request outside the project; a fixed `outcome` and `message`, and the `model_used` the backend reported (T82) |
| `GET /api/projects/{name}` | the summary plus `repo`, `default_branch`, `remote` (all three null while `settings_error` is set), `commands_check` (the stack commands that [failed on their own](project-yaml.md#checking-the-commands), empty when none did), `invalid_tickets`, `plan` (where the plan is, also while `settings_error` is set: `place`, `open_move`, the direction of a move that was cut short, `gone`, when the repository should have the plan and doesn't, and `stayed`, [why it is only on this machine](project-yaml.md#a-plan-that-stayed-on-this-machine) although the user had chosen the repository, else null), `first_plan` (true while the app offers [Generate plan](planner.md#in-the-app) and not New work), and what can run: `next_ticket` (what `run/next` would start, else null) and `idle` (`{code, ticket_ids, message}` when nothing can: `all_done`, `running`, `awaiting_approval`, `blocked`, `waiting`, `plan_not_approved` or `invalid_plan`; null with no tickets), `ready` (how many tickets could run now), `unblock_queued` (how many wait in the [unblock queue](run-loop.md#the-unblock-queue)), `agents_problem` (null, or why a role can't start, found with [the check a run makes](run-loop.md#every-role-is-checked), at most 20 s old), `tags_problem` (null, or which [ticket tags](github.md#tags) aren't on the remote yet) and `needs_model` (the default backend has no model) |
| `POST /api/projects/{name}/confirm` | `{"hash"}`: 204, [confirm the commands](project-yaml.md#confirming-the-commands) that `GET /api/projects/{name}` showed in `confirmation` (`{hash, first, changes: [{name, before, after}]}`, null when there is nothing to confirm); 409 when the repository has other values by now |
| `GET`, `PUT /api/projects/{name}/settings` | `project.yaml` as `{"settings": {...}}`, validated by the project model (a 422's `field` is the first problem's dotted path, e.g. `agents.backends.codex-cli.base_url`); [ETag](#etags-and-edit-conflicts); a save with a `tracker` block starts the sync thread; changing `commands` is 409 while a run is active |
| `GET`, `PUT /api/projects/{name}/spec` | `CONTEXT.md` as `{"content": "..."}`; ETag |
| `GET /api/projects/{name}/context` | [what `CONTEXT.md` is worth](#drafting-contextmd-from-the-code), and the job that drafts it |
| `POST /api/projects/{name}/context/draft` | `{"replace"}` (default false): start drafting it from the code: 202 with the job, or 409 with the reason |
| `POST /api/projects/{name}/context/draft/cancel` | stop the agent; answers with the job when it ended (at most 15 s) |
| `POST /api/projects/{name}/context/confirm` | `{"etag"}` of the text the user read: confirm it. 412 when it is another text by now, 409 when it is empty, being drafted, or can't be committed |
| `GET`, `POST /api/projects/{name}/audit`, `POST …/audit/cancel` | the last [audit](audit.md#api), its job and what the user decided; start one with `{"wish", "measure_only"}` (202, or 409 with the reason); or stop it |
| `PUT /api/projects/{name}/audit/choice` | the findings to leave out and the [structure to aim for](audit.md#what-you-decide), `{"leave_out", "target", "confirmed"}`; the ETag comes from `GET …/audit` |
| `GET /api/projects/{name}/tickets?status=&phase=` | `{"tickets": [...], "invalid": [...]}`; each ticket is `id`, `file_name`, `meta` (the frontmatter), `body`, `done_when` (its items, each `text`, `checked` and `check`) and `activity` (null before its first run: `attempts`, `tokens` of attempts without a cost, `cost_micro_usd` summed over those with one, the latest run's `run_id` and `reason`, and [`marks`](#ticket-marks)) and `unblock_queued` (blocked, and waiting in the [unblock queue](run-loop.md#the-unblock-queue)) |
| `GET /api/projects/{name}/tickets/{id}` | one ticket (`activity` null) with its ETag and [what the drawer shows](#ticket-detail): `run`, `attempts`, `git`, `history`, `judged` |
| `POST /api/projects/{name}/tickets` | [add a ticket](#adding-a-ticket) by hand: 201 with the ticket and its `ETag`; the daemon assigns the id |
| `POST /api/projects/{name}/tickets/draft` | `{"request"}`: start [drafting tickets](#drafting-tickets) with the planner: 202 `{"job_id"}`, or 409 with the reason it can't start |
| `GET /api/projects/{name}/tickets/draft/{job_id}` | the draft job: `state`, `error`, `run_id`, and its `drafts` with their `problems` |
| `POST /api/projects/{name}/tickets/draft/{job_id}/cancel` | stop the agent; answers when the job ended (at most 15 s) |
| `POST /api/projects/{name}/tickets/batch` | `{"tickets": [...]}`: [save edited drafts](#saving-drafts-together) together: 201 `{"tickets": [...]}`, all files or none |
| `PUT /api/projects/{name}/tickets/{id}` | `{"meta", "body"}` with `If-Match`; see [Editing a ticket](#editing-a-ticket) |
| `POST /api/projects/{name}/tickets/{id}/unblock` | `{"note", "reset_retries"}`: continue a blocked ticket's run with a new attempt whose prompt has the note (`note` 1 character or more, else 422, and at most 20,000, else 409; `reset_retries` default true gives the run its full gate and review retries again; 409 `not_blocked`) |
| `POST /api/projects/{name}/tickets/{id}/approve` (`/integrate`), `/reject`, `/discard` | see [run-loop.md](run-loop.md#api-and-cli) |
| `GET /api/projects/{name}/plan` | the [plan summary](#plan-summary): `state`, `generated_at`, `ticket_count`, `total_h`, `problems`, `stack`, `ui_commit`, `run` |
| `GET /api/projects/{name}/plan/ui-spec` | the [plan's UI spec](#the-plans-ui-spec) in parts; 404 without one |
| `GET`, `PUT /api/projects/{name}/plan/ui-spec/text` | its [text](#the-plans-ui-spec) as `{"content", "read_only"}`; ETag |
| `GET /api/projects/{name}/ui-screens` | the [screens a ticket may name](ui-spec.md#what-a-ticket-gets): `{"screens": [{"id", "route", "status"}], "reason"}`; `route` is null for a dialog, `reason` null or `{"code", "message"}` when there is no spec to name screens of (`off`, `none`, `unreadable`) |
| `GET /api/projects/{name}/ui-references` | the [reference images](#reference-images) |
| `PUT`, `PATCH`, `DELETE /api/projects/{name}/ui-references/{file_name}` | add, describe or remove one; each answers with the new list |
| `POST /api/projects/{name}/plan/cancel` | stops the planner and returns its run; 409 `conflict` when none is running ([planner.md](planner.md#api)) |
| `POST /api/projects/{name}/plan/generate`, `/plan/approve` | see [planner.md](planner.md#api); approve answers 409 `plan_invalid` with the problems while [any exist](#plan-summary) |
| `GET`, `POST /api/projects/{name}/features` | every [feature and bug](#features) and the briefs that can't be read, or add one: `{"title", "text"}`, for a bug `{"kind": "bug", "title", "happened", "expected", "steps"}`, 201 with its ETag |
| `GET`, `PUT /api/projects/{name}/features/{id}` | one brief with its text and what stands in the way, or change its title and text (`If-Match`) |
| `POST /api/projects/{name}/features/{id}/plan` | draft tickets for it alone: 202 like `plan/generate` |
| `POST /api/projects/{name}/features/{id}/discard` | `{"edited"}`: remove its draft brief and all its draft tickets, and put the UI draft back |
| `POST /api/projects/{name}/run/next`, `/run/all`, `/run/ticket/{id}` | start a run (201); 409 `conflict` naming the role when [a role can't run](run-loop.md#every-role-is-checked), as for `run/resume`, unblock and reject |
| `POST /api/projects/{name}/run/unblock` | `{"tickets", "note", "reset_retries", "then"}`: unblock 1 to 50 tickets one after another (201, the current run), the note as for one ticket, `then` `run_all` or `stop`; also accepted while Run all is going ([the queue](run-loop.md#the-unblock-queue)). 409 `not_blocked` with `problems` (`{code, message, ticket_ids}` each) changes nothing |
| `DELETE /api/projects/{name}/run/unblock/{ticket_id}` | take a ticket out of the queue (204); 404 when it isn't in it |
| `POST /api/projects/{name}/run/pause`, `/run/resume`, `/run/cancel` | the current run (or `?run_id=`); `/run/resume?run_id=` continues exactly that paused or interrupted run, 404 when it doesn't wait |
| `GET /api/projects/{name}/runs/current` | the active run, else the one that ended last, with its `mode` (`next`, `ticket`, `all`, `queue`; null for a run from before T130), phase lines, tokens and `cost_micro_usd` (null unless an API-key backend reported a cost), and `latest_seq` |
| `GET /api/projects/{name}/runs?cursor=&limit=&kind=` | the run history, [paged](#paged-run-history), each run with its attempts summed up; repeat `kind` for several |
| `GET /api/projects/{name}/runs/{run_id}` | one run with its `attempts` (number, kind, status — the verdict —, backend, tokens, times, `never_started`: it failed before its agent could start) and `resolutions`: what the [block resolver](run-loop.md#the-block-resolver) did to its ticket, in any run; work it sent back has one change, `work sent back`, with the note (also on `GET …/tickets/{ticket_id}`) |
| `GET /api/projects/{name}/follow-ups` | the [follow-ups](review.md#follow-ups) of merged tickets, newest merge first: `{"items": [...]}`, each with `ticket_id`, `kind`, `file`, `location`, `against` (`file`, `location`), `problem`, `when` (null when the reviewer didn't say) and `fix` |
| `GET /api/projects/{name}/run/kept` | the [kept work](git.md#kept-work) of cancelled and discarded tickets that git still has, newest first: `{"items": [...]}`, each with `ticket_id`, `run_id`, `ref`, `commit`, `commits` (those the default branch lacks), `how` (`cancelled` or `discarded`) and `kept_at` |
| `GET /api/projects/{name}/runs/{run_id}/events?attempt=&after=&limit=` | the run's stored events, [paged](#run-events), oldest first |
| `GET /api/projects/{name}/runs/{run_id}/attempts/{n}/gates`, `/review`, `/diff` | an attempt's [reports](#attempt-reports) as typed JSON |
| `GET /api/projects/{name}/runs/{run_id}/attempts/{n}/transcript` | the attempt's raw agent streams (`transcript.jsonl`, NDJSON) as stored |
| `POST /api/projects/{name}/github/sync` | check open pull requests now |
| `GET /api/projects/{name}/tracker` | the [tracker sync](tracker.md) state: `kind`, `state` (`off`, `ok`, `syncing`, `failed`), `pending`, `last_error` (a fixed message, never a response body), `last_synced_at`, `failed_at`; with a `tracker` block, also starts the sync thread if it isn't running |
| `POST /api/projects/{name}/tracker/push` | queue a push of every ticket: `{"queued": n}`; 409 without a `tracker` block |
| `POST /api/projects/{name}/tracker/retry` | re-queue every failed action (failures reset) and clear the `failed` state: `{"queued": n}`; 200 with `0` when nothing failed; 409 without a `tracker` block |
| `GET /api/templates` | the built-in templates: `name` (what `POST /api/projects` takes as `template`), `description`, `summary` (one line of at most 120 characters, for a card; null if the template has none) and `commands` (`install`, `lint`, `test` from its `spoolhq-template.yaml`, which the Open project dialog pre-fills) |
| `GET /api/agents` | what `spool agents` shows: each backend (installed, version, login, policy parts, `effort_levels`) and `graphify`: `state` (`ready`, `not_downloaded` or `unavailable`), `version` and `size`, the bytes of its download (both null when unavailable) |
| `GET /api/settings` | the daemon's settings, `desktop` (`{"keep_running"}`, from `[desktop]` in `config.toml`), and for each secret (`anthropic`, `github`, `clickup`) only `{"set", "source": "keychain" \| "env" \| null}` |
| `PUT /api/settings/desktop` | save `{"keep_running": bool}` to `[desktop]` in `config.toml`, keeping the file's other lines; 409 `config_not_saved` when the file sets it in a way that can't be edited safely (an inline table, a dotted key) |
| `GET`, `PUT /api/settings/agents` | `{"default_backend", "default_model"}`, each a string or null: what [a new project starts with](project-yaml.md#defaults-for-new-projects), in `[agents]` of `config.toml`; the file's other lines stay |
| `GET /api/agents/models?backend=`, `POST /api/agents/test` | the model suggestions and the test of a project, for the default of new projects |
| `PUT`, `DELETE /api/settings/secrets/{name}` | store `{"value"}` in the OS keychain, or remove it (204) |
| `POST /api/settings/secrets/{name}/test` | [try the stored secret](#testing-a-secret) against its provider: `{"ok", "message"}` |
| `GET`, `POST /api/settings/endpoints` | list the [custom endpoints](agents.md#custom-openai-compatible-endpoints) (`name`, `base_url`, `wire_api`, `label`, `key_set`, `last_test`), or add one (201; `key` optional, write-only, to the OS keychain); 409 `endpoint_exists` for a taken name |
| `PUT`, `DELETE /api/settings/endpoints/{name}` | change an endpoint (no rename; `key` left out keeps the stored one), or remove it and its keychain entry (204) |
| `POST /api/settings/endpoints/test` | the Reachable and Calls tools probes against the body's values, saved or not (`key` and `model` optional); kept as `last_test` on the saved endpoint it matches |
| `WS /api/projects/{name}/events?since=` | [live events](#event-websocket) |
| `POST /api/shutdown` | [stop the daemon](#shutdown): cancel every active run, then exit; `{"cancelled": [run, …]}` |

An attempt's file is read from the attempt folder the run log names, by a fixed file name; the folder must resolve inside the workspace's `runs/`, and the file must not be a symlink and must resolve inside the folder. An unknown run or attempt is 404 `not_found`; a file the attempt's step hasn't written yet (or never will: no review after failed gates) is 404 `not_ready`.

A secret's value is write-only: it goes to the OS keychain (service `spoolhq`, through `keyring`) and is never returned, logged or written to a file. An environment variable (`ANTHROPIC_API_KEY`, `SPOOLHQ_GITHUB_TOKEN`, `SPOOLHQ_CLICKUP_TOKEN`) wins over the keychain, as it does where the secret is used. Without a usable keychain the answer is 409 `keychain_unavailable`.

## Creating a project

`POST /api/projects` takes:

| Field | |
| --- | --- |
| `name` | `^[a-z][a-z0-9-]{0,39}$` ("Use lowercase letters, digits and hyphens, starting with a letter"); no project of that name may exist |
| `source` | `template`, `existing`, `empty` or `plan` (a repository that has a SpoolHQ plan) |
| `repo_path` | absolute. `existing`: a git repository with a commit and a branch checked out, without a SpoolHQ plan and not a folder inside it; `plan`: the same, with a plan on the checked-out branch; otherwise a folder that doesn't exist yet (its parent must) or is empty |
| `template` | `template` only: a name from `GET /api/templates`. No git URLs or local paths, since a Copier template can run code (`spool init` takes them; the request has no `template_ref` or `branch`) |
| `commands` | `install`, `lint`, `test`; each required for `template` and optional otherwise, same no-shell rule as `project.yaml` |
| `git_remote`, `merge_preset`, `clickup_list_id` | optional. `git_remote` is never taken from the repo's origin; for `existing`, one the repo [blocks with a push URL](github.md#a-push-url-that-points-elsewhere-blocks-pushing) is refused, and for `template` and `empty` it must be reachable and have no branch: "This GitHub repository already has commits. Clone it and open the folder instead." `merge_preset` is `direct_unless_risky` (default), `always_pr` or `always_direct` ([below](#merge-presets)) |
| `plan` | where the plan goes: `repository` (default) or `machine` ([two files](project-yaml.md#a-plan-in-the-repository-two-files)) |

With `source: "plan"` only `name`, `repo_path`, `git_remote` and `clickup_list_id` may be set. The plan brings the rest, so `template`, `commands.*`, `merge_preset` and `plan` are refused by name: "The repository's SpoolHQ plan sets that".

The path comes from the webview, so it is untrusted: it is resolved, and refused when it is the disk root, the home folder itself, inside the projects folder, the worktrees folder or `~/.spoolhq`, or a symlink. Every check runs before the job starts; a refusal is 422 with `field` (`name`, `repo_path`, `template`, `commands.test`, …) and no job.

Uncommitted changes stop neither `existing` nor `plan`: SpoolHQ never commits, stashes or removes them.

The job then runs its steps, each `pending`, `running`, `passed`, `failed` or `skipped`, with `duration_s`. For `template` and `empty`:

1. **Create workspace** (`workspace`): `<projects>/<name>/` with `project.yaml`, the starter `CONTEXT.md`, `tickets/` and `runs/` (and `TEMPLATE.md` for a template).
2. **Prepare repo** (`repo`): Copier generates the template into `repo_path` (no trust, [templates](templates.md#no-trust)); `empty` creates the folder if needed and runs `git init -b main`.
3. **Check commands** (`commands`): install (600 s), then lint and test (300 s each), once each in the repo through the gates code (no shell, scrubbed environment). An unset command is skipped; with none the step is `skipped`. `passed` lists the commands that passed so far (the app shows "2 of 3 passed").
4. **Initial commit** (`commit`): `chore: generate from <template> <ref>` for a template, `git commit --allow-empty -m "Initial commit (SpoolHQ)"` for `empty` (hooks and signing off, your git identity required). With a remote its title is "Initial commit and push": it is pushed to the branch of the same name, never forced. A failed push fails the job with the field `git_remote`.
5. **Put the plan into the repository** (`plan`), only with `plan: "repository"`: the usual [move](project-yaml.md#moving-the-plan), with the commit `docs: add SpoolHQ's plan`, which is pushed when there is a remote. When it can't be done, the job still succeeds: the step is `skipped`, its `message` says why, and the plan stays on this machine.

`existing` has the steps **Create workspace**, **Put the plan into the repository** (with `plan: "repository"`; skipped while there are uncommitted changes) and last, when the project is complete, **Check commands**. Each given command runs once in a temporary detached worktree of the branch's last commit at `<worktrees>/<name>/T00` (made through `run_git`, hooks off), never in your checkout, so ignored files like `.env` aren't there. Nothing that goes wrong here undoes the project:

- A command that fails, times out or can't start is in `failed`, the step ends `skipped` with a line for each in `message` and the first one's `output`, and the project keeps the [failure](project-yaml.md#checking-the-commands). A failing test reads "Your tests fail before any change: <command>".
- The other commands are still checked, but lint and test aren't when install didn't pass. Without a command the step is `skipped`.
- The worktree is removed afterwards. One that a crashed daemon left behind is removed by the startup worktree cleanup (`T00` is never a ticket id).

`source: "plan"` has one step, **Open the plan** (`open`). It writes the workspace and runs nothing; the project then waits until its commands are [confirmed](project-yaml.md#confirming-the-commands).

A failed step has a fixed `message` ("The test command failed"), the trimmed `output` and the request `field` that caused it (`commands.test`, `repo_path`, `template`). The job's `state` is `running`, then `succeeded`, `failed` or `cancelled`. Jobs live in the daemon's memory for an hour after they end; a restart forgets them. When the `plan` step was skipped, the app says why before it opens the project. It polls `GET /api/jobs/{job_id}` every 500 ms only while a job runs, since no project event stream exists before the project does.

### A project being created

While a running job holds a project, `GET /api/projects` and `GET /api/projects/{name}` report it with `run_state: "creating"` and the job's `job_id`, and read nothing else: its `project.yaml` is written before the repo exists, so it is not validated (no `settings_error`), and the other fields keep their defaults (`needs_you` 0, no `run`). Home shows "Creating…", and the project panel shows the job's checklist instead of its tabs (it opens on Spec when the job succeeds, and says "This project wasn't created" when it fails or is cancelled). When the job ends the usual state takes over; a rolled-back project is gone from the list.

### Rollback

`can_cancel` says whether a cancel changes anything, and `complete` whether the project is there and stays. Before `complete`, a cancel undoes everything. While `existing` checks its commands both are true: a cancel only ends the check (the app's **Skip the check**). `can_cancel` turns false when the first push or **Put the plan into the repository** begins; then `POST /api/jobs/{job_id}/cancel` changes nothing, waits and answers with the job as it ended. A failed first push still undoes what is on this machine.

On a failure or cancel the job deletes exactly the paths it created, newest first, and records the result in `rollback`: `removed` (each deleted path) and `left` (any it couldn't delete; empty when the rollback is complete). It never deletes or changes anything that existed before: a folder that existed empty stays, emptied of what the job wrote, and an existing repository is never touched. Deleting never follows a symlink. The projects folder is removed only if the job created it and it is still empty.

While an ended job is kept (an hour) and its `left` isn't empty, `GET /api/projects` lists that project with `run_state: "cleanup_failed"`, the `job_id` and `left`, and nothing else (in place of its workspace, if that was left behind too). Home shows it as a Needs-you card, "Couldn't clean up <name>", with **Dismiss** (`POST /api/jobs/{job_id}/dismiss`); the app also shows a toast when a Cancel's rollback leaves something behind.

### Deleting a project

`GET /api/projects/{name}/deletion` says what would go: `workspace`, `repo` (null when `project.yaml` can't be read), the number of `tickets` and of `worktrees` with unmerged work, `repo_problem` (why the repository can't go too, or null), `uncommitted` files, `has_remote`, and `unpushed`, the commits no remote has (null without a remote, or when git can't tell). `kept` is the number of cancelled or discarded runs whose [finished attempts are kept](git.md#kept-work) in the repository: they always go, and `unpushed` doesn't count them.

`POST /api/projects/{name}/delete` takes `delete_repo` (default `false`) and `confirm_name`, needed only with `delete_repo`. It never takes a path. The answer lists what was `deleted` and what is `left` because it couldn't be. In this order it deletes:

1. The project's worktrees, those of checks included, and the branches that carry [SpoolHQ's marker](git.md#the-ownership-marker) and a name SpoolHQ gives. When another project uses the same repository, only the branches of this project's worktrees go.
2. The run log is closed, and the project's event streams end with 4404.
3. The workspace, renamed to a hidden name first. The daemon's next start deletes a leftover one.
4. The gate cache and the empty worktrees folder.
5. With `delete_repo`, the repository's folder.

Symlinks are removed, never followed. Merged commits, tags, ClickUp tasks and pull requests stay. A project whose `project.yaml` or run log can't be read can be deleted, without its repository; the `feat/…` branches stay when the settings don't say which repository it is.

It answers 409 and changes nothing while a run runs or is paused ("Cancel the run first"), a plan is generated ("Cancel planning first"), or acceptance cases, a ticket draft or the project itself are being written ("Wait until … is finished"). Nothing starts in a project while it is being deleted.

With `delete_repo` it also answers 409, before anything is deleted, unless all of this holds (`field` is `delete_repo` or `confirm_name`):

- `repo` in `project.yaml` is a real folder, not a symlink, the top level of its repository, with its git data inside.
- It isn't, and doesn't contain, the home folder, SpoolHQ's home, the projects or worktrees folder, or the checkout SpoolHQ runs from, and isn't inside SpoolHQ's folders.
- No other project uses it, a folder inside it or one around it. A project whose settings can't be read counts as one that may.
- `confirm_name` is exactly the project's name.

`spool project delete <name> [--delete-repo]` does the same without the daemon, and refuses while the daemon runs. It shows the list and asks for the name; `--yes` skips the question, but not with `--delete-repo`.

### Merge presets

Each preset is written as `project.yaml` [`merge_policy`](merge-policy.md) keys:

| Preset | `merge_policy` |
| --- | --- |
| `direct_unless_risky` | nothing written: the defaults |
| `always_pr` | `protected_paths: ['**']`: every change matches, so every ticket needs you (a pull request with a remote) |
| `always_direct` | `max_diff_lines: 100000`, `protected_paths: []`: the diff-size and protected-path rules are off; `review_required` and an unreadable review (`needs_human`) still send the ticket to you |

### Projects without commands

Stack commands are optional in `project.yaml`. Without a `test` command a project can't run tickets. While its repository is empty, a plan [chooses its stack](planner.md#choosing-the-stack): `plan/generate` works once there is a spec (409 "Write a spec first" before), `next_ticket` is null, and `idle` is null or `plan_not_approved`. Drafting a ticket answers 409 "Generate a plan first; it chooses the stack".

A project that has code but no `test` command can be planned when SpoolHQ [can set the commands up](planner.md#existing-code-without-a-test-command). When it can't, the project detail's `setup_refusal` says why, for the user, `idle` has code `no_commands` with the same message, and `plan/generate` and planning a feature answer 409 with it. `setup_refusal` is null otherwise. `run/next` answers 409 "This project has no test command yet. Set it in Settings", and drafting a ticket answers 409 with the refusal, or "Plan new work first; its first ticket sets the commands up. Or set the test command in Settings".

After the approval, `waiting_commands` is `{ticket, commands}` until that ticket is done: those of `install`, `lint`, `test` and `lock` that only work once it is merged. Otherwise it is null.

## Plan summary

`GET /api/projects/{name}/plan` is what the Tickets tab's draft banner shows:

| Field | |
| --- | --- |
| `state` | `planning` while the planner runs in this daemon, else `draft` (any draft ticket), `approved` (tickets, none draft) or `none` (no tickets) |
| `generated_at` | when the planner last wrote the plan (`.spoolhq/plan.json`), or null |
| `feature` | the [feature](planner.md#planning-one-feature) or [bug](planner.md#planning-a-bug) that the waiting drafts are for, like `F01` or `B01`, or null for a plan of the whole product |
| `ticket_count`, `total_h` | the drafts and their summed estimate while the plan is a draft (what approving moves), every ticket otherwise |
| `problems` | each `{code, message, ticket_ids}`, in this order: `invalid_ticket` (a file that doesn't load; `ticket_ids` from its file name), `unknown_dependency` (the ticket and the missing id), `cycle` (its members in work order, from the lowest id: `T07`, `T08`, `T09` for T07 → T08 → T09 → T07), `duplicate_id`, `missing_done_when` (a ticket that isn't done and has no "Done when" items), `feature_changed` (a feature's brief isn't as it was planned, or is gone), `setup_ticket` (the ticket that sets a new stack up is gone, or a ticket doesn't depend on it), `ui_spec_invalid` (`UI.md` is missing, can't be read or has errors, [its files](ui-spec.md#the-committed-files) can't go into the repository, or the UI spec there changed since the feature was planned), `unknown_screen` (a ticket names a screen that `UI.md` doesn't have), then `stack_changed` (the project is no longer what the plan's stack was chosen for) |
| `warnings` | the same shape, never blocking: `unanchored_criteria` and `undeclared_interface` per ticket, `unrunnable_command` per item, one `unvalidated_checks`, one `ui_spec`, one `uncovered_screens` (the screens no ticket builds; of a feature's plan only the feature's own), `ui_spec_edited` per committed file of the UI spec that you changed and approving replaces, `ui_shell`, with the tickets to look at or none when no ticket builds the shell ([planner](planner.md#screens-and-the-app-shell)), one `small_tickets`, `large_ticket` and `unmatched_deletions` per ticket ([planner](planner.md#warnings-about-size-deletions-and-commands)), and `uncovered_part` per part of the spec, `untested_interface` and `no_data_value` per ticket ([planner](planner.md#the-plan-against-the-task)), and one `not_understood` when the plan doesn't say how it read the task |
| `not_built` | the parts of the spec that a draft plan [leaves out](planner.md#the-plan-against-the-task), one `{part, text, why, note}` each; `why` is `person` or `out_of_scope` |
| `understood` | [how the planner read the task](planner.md#what-the-planner-understood) in a draft plan, one `{text, kind, parts}` each, `assumed` before `stated`; `parts` holds `{part, text}` with the part's first words. All of it is untrusted text |
| `missing_inputs` | the [files the user has to provide](planner.md#files-the-user-has-to-provide) and that aren't ready, one `{path, state, ticket_ids}` per path; `state` is `missing`, `empty` or `uncommitted`. Read again on every request. Approving isn't refused for them |
| `stack` | what approving applies, or null: `{template, existing, summary, reason, commands, languages, dependencies, setup_ticket}`. Set while a draft made for a [chosen stack](planner.md#choosing-the-stack) waits for approval. For a [new stack](planner.md#a-new-stack) `template` is null, `languages` lists its languages, `dependencies` maps each to its package names, and `setup_ticket` is the ticket that approving lets use them; with a template these are `[]`, `{}` and null. `existing` is true for [existing code](planner.md#existing-code-without-a-test-command): `dependencies` are then the packages to add, and `commands` all commands as they will be. `reason`, a new stack's `summary` and the package names are the agent's text (untrusted) |
| `ui_commit` | what approving [commits for the UI](planner.md#approving-a-plan-with-a-ui), or null when that is nothing: `{spec, images, folder}`. `spec` says whether a file of the UI spec changes, `images` lists the untracked reference images it adds (repo-relative, untrusted names), and `folder` is where they are |
| `run` | the planner's latest run, or null: `{id, attempt, status, reason, started_at, ended_at, feature}`. `feature` is the id it planned, null for the whole product and for runs from before T143. `runs/current` may be a ticket's run at the same time, so follow the planner here. The acceptance-case run after an approval is not one of these |

`POST …/plan/approve` checks the same problems first. With any, it answers 409 and changes no file:

```json
{"error": {"code": "plan_invalid", "message": "cannot approve the plan: cycle: T01 → T02 → T01", "problems": [{"code": "cycle", "message": "cycle: T01 → T02 → T01", "ticket_ids": ["T01", "T02"]}]}}
```

Without problems every draft becomes `ready` (200 `{"approved": [...]}`); with no drafts it is 409 `conflict` "nothing to approve".

## The plan's UI spec

`GET /api/projects/{name}/plan/ui-spec` reads the workspace's [`UI.md`](ui-spec.md), also while the planner still works. All of it is untrusted text: show it as text or as Markdown without HTML.

| Field | |
| --- | --- |
| `path`, `summary` | the file, and the counts (`UI spec: 6 screens (…), 1 assumption`), or null when it can't be read |
| `no_ui` | the reason when the task has no UI, else null |
| `sections` | the shared sections as `{name, text}` in the file's order |
| `screens` | each `{id, status, route, references: [{path, mark}], text}`, without the field lines in `text` |
| `raw`, `problems` | an edited file with errors: its whole text, and each `{line, message}`. A missing image or source file is only a problem; the parts are still there |

404 `not_found` when there is no `UI.md` yet, or when `context.ui_spec` is off.

`GET …/plan/ui-spec/text` gives the file as it is stored, and in `read_only` why it can't be edited now, or null: planning runs, the plan is approved (`The UI spec is approved. To change it, generate a new plan`), or the file isn't UTF-8 or is over 1 MB. After a plan run that failed it can be edited; the next run keeps the edited text. `PUT` takes `{"content"}` with `If-Match` like [the spec](#etags-and-edit-conflicts), saves it also with errors, and answers 409 with that reason when it is read-only.

## Features

A [feature](planner.md#planning-one-feature) is a brief and the tickets planned from it. The routes do what `spool feature` does, with the same words when they refuse. A [bug](planner.md#planning-a-bug) is the second kind of brief and has the same routes, as `spool bug`. An id is `F` or `B` and at least two digits, else 422.

`kind` is `feature` or `bug`. POST and PUT take it, with `feature` as the default. A feature has `text`; a bug has `happened`, `expected` and, if you like, `steps` in its place. The fields of the other kind are 422, and so is a PUT with another kind than the brief has: `B01 is a bug, and stays one`.

`GET …/features` gives `features`, each `{id, kind, title, created, state, approved, tickets}`, and `invalid`, the briefs that can't be read: `{id, kind, file_name, errors}`, where `id` is null when the file's name holds none. A feature that only draft tickets still name is there too, with `file_name` null and `The brief of F01 is gone`. `GET …/features/{id}`, POST and PUT answer with one feature and its ETag:

| Field | Meaning |
| --- | --- |
| `title`, `created`, `text` | the brief, untrusted; all null when it can't be read or is gone, and then there is no ETag |
| `happened`, `expected`, `steps` | the parts of a bug's report, `steps` empty when there are none; null for a feature. `text` is then the whole report with its headings |
| `errors` | what is wrong with the files that have its id, else empty. Beside a brief of the repository it names the draft here that has the same id |
| `state`, `approved` | `draft`, `open` or `done`; `approved` once a ticket of it is, or its brief is in the repository |
| `tickets`, `edited` | the ids of its tickets, and of the drafts that the user changed; `UI.md` is in `edited` too when the user changed the one that its design run wrote |
| `plan_blocked`, `edit_blocked`, `discard_blocked` | why it can't be planned, edited or [discarded](planner.md#discarding-a-feature) now, or null. The same code refuses the action, and work going on in the daemon counts |

- An unknown project or feature is 404. A title or text that isn't allowed is 422 with every problem, one per line. Any other refusal is 409.
- PUT needs `If-Match` (else 428). An old ETag is 412 `edit_conflict` with the present `etag` and `current`, as for [every other file](#etags-and-edit-conflicts); nothing changes.
- `discard` takes in `edited` the ids, and `UI.md`, that the user agreed to lose, as GET gave them. It puts the [UI draft](planner.md#discarding-a-feature) back as it was before the feature. When they aren't the present ones it is 409 and nothing changes. It answers `{"tickets", "edited"}`: what went, and which of it was edited.

## Reference images

The PNG and JPEG files in `context.ui_references_dir` for the [design run](planner.md#the-design-run). Names and notes are untrusted text.

| Field | |
| --- | --- |
| `enabled` | `context.ui_spec`; when false no design run uses the images |
| `folder` | the folder in the repository |
| `images` | each `{name, size, committed, note, view, problem}`, subfolders included; `name` is the path in the folder, and `problem` says why the file would stop the design run |
| `skipped` | each `{name, reason}`: files the design run leaves out |

`PUT …/{file_name}` takes `{"content": "<base64>", "note", "view", "replace"}` and commits the image to the default branch as `docs: add UI reference <name>`. Nothing is written when it is refused:

- 422: a name with anything but letters, digits, spaces, `.`, `_` and `-`, over 100 characters, with a leading dot or another ending than `.png`, `.jpg` or `.jpeg`; content that isn't base64, doesn't start like the format its name says, or is over 5 MiB; a note over 200 characters.
- 409 `already_exists`: an image of that name without `"replace": true`, or one whose name differs only in case.
- 409 `conflict`: 20 images already, a symlink in the path, a checkout with uncommitted changes, another branch checked out, or a default branch that moved three times.

`PATCH …/{file_name}` sets `note`, `view` (`current` or `target`) or both, null to clear one, without a commit. `DELETE …/{file_name}` removes a committed image as `docs: remove UI reference <name>`, any other from the folder. Both answer 404 for a name that isn't listed.

Each of these also takes the name as `?file_name=` on the list's own path, where `POST` does what `PATCH` does. The app uses that form: its bridge passes neither `PATCH` nor percent-encoded paths.

## Testing a secret

Settings' **Test** button. `{name}` is `anthropic`, `github` or `clickup` (422 otherwise). The daemon reads the secret the way it uses it (environment first, then the keychain) and makes exactly one read-only HTTPS `GET`:

| Secret | Call |
| --- | --- |
| `anthropic` | `https://api.anthropic.com/v1/models` with `x-api-key` and `anthropic-version: 2023-06-01` |
| `github` | `https://api.github.com/user` with `Authorization: Bearer …` |
| `clickup` | `https://api.clickup.com/api/v2/user` with `Authorization: …` |

The URLs are fixed in the code (`services/secrets/check.py`); redirects are not followed and the timeout is 10 s. The answer is always 200 with `ok` and one fixed `message`: `Key works` (200), `Not set` (no call made), `Rejected (401)`, `Rejected (403)`, `Timed out`, `Couldn't reach <provider>` (no answer), or `Unexpected response (<status>)` (anything else, a redirect included). The secret, the provider's body and its headers never reach the answer; the log gets one line with the secret's name and the message. The result isn't stored.

### Looking at a folder

`POST /api/repos/inspect` with `{"path"}` says what a folder is, so that the next step fits. It applies the `repo_path` checks above (absolute, not the disk root, home or SpoolHQ's folders, not a symlink) and answers with `path` (resolved), `name` (a free project name made from the folder's: `My App` gives `my-app`, or `my-app-2`) and the first `kind` that fits:

| `kind` | The folder | Also set |
| --- | --- | --- |
| `new` | doesn't exist, or is empty | |
| `project` | SpoolHQ has a project on this very folder, however the path is spelled | `projects`, all their names |
| `inside` | is a part of a repository | `root`, the repository's folder |
| `no_git` | has files but no repository, or one without a commit | |
| `plan` | a repository whose checked-out branch has a SpoolHQ plan | `plan`: `branch`, `tickets`, `done`, `problem`, why it can't be opened, or null, `dirty` as in `code`, and `origin` and `origin_push_blocked` as in `code` |
| `code` | any other git repository | `code`, below |

It reads files and asks git, and starts nothing: no command, hook, filter or monitor that the repository names. Repo files are untrusted: symlinks are skipped and each is read up to 1 MB. A dirty repo is reported, not refused; one that git can't work with, or with no branch checked out, is 422. `code` has:

| Field | |
| --- | --- |
| `branch` | the checked-out branch |
| `clean`, `dirty` | whether there are uncommitted changes, and their `git status` entries (`" M src/a.py"`) |
| `origin` | `origin`'s URL when it is a GitHub HTTPS or SSH URL, without any login in it, else null |
| `origin_push_blocked` | whether the repo's `pushurl` [blocks pushing to `origin`](github.md#a-push-url-that-points-elsewhere-blocks-pushing), so `git_remote` would be refused |
| `commands` | `install`, `lint`, `test` and the `source` file, from the first of: a `justfile` with matching recipes (`just install`…), a `Makefile` with matching targets (`make install`…), `package.json` (`<pm> install`, `<pm> run lint` and `<pm> test` when those scripts exist; `pm` is pnpm with `pnpm-lock.yaml`, yarn with `yarn.lock`, else npm), `pyproject.toml` with `uv.lock` (`uv sync`, `uv run ruff check .` when ruff is configured, `uv run pytest` when pytest is a dependency). Anything not detected is null |
| `agent_settings` | the repo's own agent settings files ([repo safety](agents.md#repo-safety)), which runs ignore |
| `notes_dir` | where SpoolHQ will keep its [notes](integration.md#notes-files), read from the checked-out commit: `docs/spoolhq` when the repo has notes files of its own, else `.`. For `docs/spoolhq` the dialog and `spool init` say "SpoolHQ keeps its notes in docs/spoolhq. Your own notes files aren't changed." |
| `notes_missing` | which of `PROGRESS.md` and `DECISIONS.md` don't exist; the first merge creates them. Empty when `notes_dir` is `docs/spoolhq` |
| `branch_notice` | `SpoolHQ will merge tickets into <branch>` when the checked-out branch isn't the repo's default (the branch `origin/HEAD` names, or `main` or `master` when there is no `origin/HEAD`), else null. Tickets merge into the checked-out branch, so a feature branch would receive them; the dialog shows it as a warning |

In the app, **Open project** asks this for the chosen folder and shows the next step: the form for a new project, for an existing repository or for one with a plan, the project itself, the commands that make a first commit, or the repository's own folder. The dialog never copies `origin` into the remote field; it offers it with **Push to origin**, or says that the repo blocks it. A line next to Create says [what is pushed where](github.md#choosing-a-push-target). `spool init` prints the same line after creating the project and, with `--source existing --remote <url>`, the branch notice before.

## Shutdown

`POST /api/shutdown` (token required) is how the desktop app quits a daemon it started ([packaging](packaging.md#closing-quitting-and-the-tray)). Each project's working run is cancelled the way `run/cancel` does it: the agent is stopped, the worktree and branch removed, the ticket goes back to `ready` and the run is marked `cancelled` ("cancelled by the user"), not `interrupted`; each run's worker gets 10 s. A paused run stays `paused`, and the next daemon takes it back. Then the event streams close (1001) and `spool serve` exits with code 0 once the answer is sent. The answer lists the cancelled runs as they ended; an idle daemon answers `{"cancelled": []}`.

## Checking the stack commands

`POST /api/projects/{name}/commands/check` with `{"commands": {"install", "lint", "test"}}` checks the ones given, such as a text that isn't saved yet; without `commands` it checks the project's own. Each runs once, in that order, on the default branch's last commit in a temporary worktree, as [at opening](#creating-a-project): no shell (shell syntax is 422 with `field: "commands.lint"`), the gates' environment and the project's `gates.timeouts`. Lint and test usually need the install command in the same copy, so the app sends it along. Nothing in the checkout changes.

The answer is 202, because tests take longer than a request may. `GET` gives the latest check since the daemon started, or null: `state` (`running`, `done`, `stopped`, or `failed` when there could be no copy, for `message`), `commands`, and `results` with `gate`, `command`, `status` (`passed`, `failed`, `timed_out`, `error`) and the trimmed `output` without control characters. `…/cancel` stops it and answers once the copy is gone.

It is 409 `not_confirmed` while the repository's commands [wait for you](project-yaml.md#confirming-the-commands), and 409 `conflict` while a run, another check, a move, a deletion or the creation of the project is going on. What failed is kept as `commands_check` ([project-yaml.md](project-yaml.md#checking-the-commands)).

## Errors

Every non-2xx answer has one shape:

```json
{"error": {"code": "edit_conflict", "message": "the file changed since you loaded it; reload and edit again", "field": null}}
```

`code` is snake_case and stable; `message` is for people; `field` names the offending input when there is one (`limit`, `cursor`, `meta.title`). Messages never repeat request values. Codes in use: `bad_request`, `bad_host`, `unauthorized`, `not_found`, `method_not_allowed`, `validation_error` (422), `conflict` (409, a refusal with the reason), `not_confirmed` (409: [nothing runs](project-yaml.md#confirming-the-commands) before the repository's commands are confirmed), `run_locked`, `not_blocked`, `invalid_transition`, `plan_invalid` (409, with `problems`), `template_error`, `keychain_unavailable`, `precondition_required` (428), `edit_conflict` (412), `payload_too_large` (413), `limit_too_large` and `invalid_cursor` (400).

## ETags and edit conflicts

Tickets, the spec and `project.yaml` carry an `ETag`: the quoted SHA-256 of the file's bytes, on every GET and after every successful PUT.

1. GET the file; keep its `ETag`.
2. PUT the edit with `If-Match: <that ETag>`. Without `If-Match` the answer is 428 `precondition_required`.
3. If the file changed in between (another client, `spool tickets edit`, an editor), the answer is 412 `edit_conflict` with the current `etag` and `current` content (as the GET returns it) inside `error`, and the file is left as it is. Show the user both, then PUT again with the new ETag.

The daemon reads the bytes, hashes and compares them, and writes (a temp file in the same folder, then `os.replace`), all under the project's edit lock, so two API edits never both win. Writers outside the daemon don't take that lock: an editor saving in the moment between the compare and the replace is overwritten. The window is a few milliseconds.

A ticket PUT goes through the ticket store, so only frontmatter keys whose value changed are rewritten and the body is kept byte for byte (an unchanged PUT writes the same bytes); a status change must be allowed by the scheduler's transition table (409 `invalid_transition`), and the id must still match the file name (422).

### Editing a ticket

A ticket can be edited while it is `draft`, `ready` or `blocked`; while it is `running` or `awaiting_approval` a PUT is 409 `ticket_locked` ("T05 is locked while running"). Only what the edit changes is checked, so an old ticket can still be fixed one part at a time; each refusal is 422 `validation_error` with the field, and nothing is written:

| Refused | `field` | Message |
| --- | --- | --- |
| a changed `depends_on` naming a ticket that doesn't exist | `meta.depends_on` | `T01 depends on T99, which does not exist` |
| a changed `depends_on` that makes a cycle through this ticket | `meta.depends_on` | `cycle: T01 → T03 → T01` |
| changed `screens` with one the UI spec doesn't have | `meta.screens` | `'bookz' is not a screen of the UI spec, which has: books, book-detail` |
| `ui_shell` set without a UI spec | `meta.ui_shell` | `This project has no UI spec, so a ticket can't change the app shell` |
| a changed body without "Done when" items | `done_when` | `“Done when” needs at least one checklist item` |

### Adding a ticket

`POST …/tickets` takes what the Add ticket form holds; `spool tickets new` calls the same service:

| Field | |
| --- | --- |
| `title` | required, not blank |
| `scope` | markdown, default empty: everything above the "Done when" heading |
| `done_when` | required: the checklist as markdown, one `- [ ] …` line per item |
| `depends_on` | ticket ids, default none |
| `estimate_h` | default 1 |
| `review_required` | default false |
| `phase` | default: the highest phase the project has (0 without tickets) |
| `allow_deletions` | anchored globs of test files the ticket may delete, default none ([rules](ticket-format.md#allow_deletions)); written only when given |
| `screens` | ids of [screens of the UI spec](ui-spec.md#what-a-ticket-gets) it builds or changes, default none; written only when given |
| `ui_shell` | whether it changes the app's shell, default false; written only when true |

There is no `id` field (sending one is 422 `id`). The daemon takes the number after the highest one in `tickets/` (`T43` after `T42`), counting files that don't load, so a gap is never filled; with `T01`, `T02` and `T05` the next is `T06`. The file is `<id>-<slug>.md`, the slug built from the title like a branch name. The id is taken and the file written under the project's edit lock, so two requests at once get different ids.

The status is `ready`, since you wrote it; while a draft plan waits for approval (plan `state` `draft`) it is `draft`, and approving the plan approves it too.

Refusals are 422 `validation_error` with the field, and nothing is written:

| Refused | `field` | Message |
| --- | --- | --- |
| a dependency that doesn't exist | `depends_on` | `depends on T99, which does not exist` |
| a dependency that sits in a cycle | `depends_on` | `cycle: T01 → T03 → T01` |
| no "Done when" items | `done_when` | `“Done when” needs at least one checklist item` |
| a screen the UI spec doesn't have | `screens` | `'bookz' is not a screen of the UI spec, which has: books, book-detail` |
| screens, or the shell, without a UI spec | `screens`, `ui_shell` | `This project has no UI spec, so a ticket can't name screens` (or that it is turned off, or why it can't be read) |
| an over-broad deletion glob | `allow_deletions` | `allow_deletions: Value error, '*.py' has no directory: …` |

The answer's `warnings` (also after `PUT …/tickets/{id}` and in a batch's tickets; null when a ticket is only read) lists each `allow_deletions` glob that matches no file tracked in the repo yet, like `allow_deletions: 'backend/tests/gone/**' matches no file in the repo yet`; the ticket is saved anyway.

A project needs no spec to run such a ticket: `next_ticket` names it, and `run/next` starts it (the `test` command is still required).

### Drafting tickets

`POST …/tickets/draft` takes `{"request"}`, 1 to 2,000 characters with at least one that isn't a space (else 422 `request`), and starts a job that runs the planner role's backend once, read-only, with the planner's policy, turns and budget (see [planner.md](planner.md#drafting-tickets)). It refuses to start, with 409 and a message the form can show as is:

| Refused | `code` | Message |
| --- | --- | --- |
| the planner's backend can't run | `agent_unavailable` | `No agent is ready to draft tickets: the planner can't run: <reason>` |
| a run is going | `run_locked` | `a run is already active in 'demo' (T07, run 3)` |
| the plan is being generated | `run_locked` | `a plan is being generated for 'demo'` |
| no `test` command | `conflict` | [why](#projects-without-commands), and what to do |

`GET …/tickets/draft/{job_id}` reads the job while it runs and for an hour after it ends (then 404, like a job of another project). `state` is `running`, `succeeded`, `failed` (with `error`, for example `The planner's answer couldn't be read`) or `cancelled`. Once it succeeded, `drafts` holds 1 to 3 drafts in ref order:

| Field | |
| --- | --- |
| `ref` | `D1`, `D2` or `D3` |
| `title`, `scope` | one line; markdown with one `- …` line per scope bullet |
| `done_when` | a list of items; the last is `` `<test command>` passes `` |
| `depends_on` | existing ticket ids and other drafts' refs |
| `estimate_h`, `review_required`, `phase` | as the model gave them |
| `allow_deletions` | anchored globs of the test files the draft's scope removes; empty by default |
| `inputs` | paths of the files it reads, as the model gave them |
| `screens`, `ui_shell` | the UI spec's screens it builds or changes, also unknown ones; empty and false without a UI spec |
| `problems` | `{code, message, field, blocking}` each; the draft can be saved as is when none is `blocking` |

Problem codes: `schema` (a field missing or of the wrong type, or an unknown key: the field is left empty), `unknown_dependency`, `cycle` (through other drafts or existing tickets), `missing_done_when`, `estimate_too_high` (over 8 h; under 0.5 h is `schema`), `unknown_screen` (one the UI spec doesn't have) and `broad_glob` (an `allow_deletions` glob that isn't [anchored](ticket-format.md#allow_deletions)), and `unrunnable_command` (an item [names a command nobody runs](planner.md#warnings-about-size-deletions-and-commands); the only one that isn't blocking). A problem never fails the job. Nothing is written to `tickets/`; the job's usage is recorded as a run of kind `draft`, which `GET …/runs?kind=ticket&kind=describe` (the past-runs table) leaves out.

### Drafting CONTEXT.md from the code

`GET …/context` ([planner.md](planner.md#describing-an-existing-project)):

| Field | |
| --- | --- |
| `state` | `missing`, `unconfirmed` or `confirmed` |
| `offered` | SpoolHQ can draft it from the code |
| `described` | it was drafted from the code: `POST …/plan/generate` answers 409 with the reason |
| `edited` | a new draft would replace what the user wrote; without `replace` it is refused |
| `commit` | the commit that was described, or null |
| `unconfirmed` | what the code doesn't show: `{claim, source, why}` each, untrusted; empty once confirmed |
| `shortened`, `left_out` | the features whose text was cut to fit, and those that didn't fit at all: `{name, what}` each, with the full text, untrusted; empty once confirmed |
| `planner_backend`, `planner_model`, `planner_effort` | what a draft would run with; the model is null for the backend's default, the effort for the model's |
| `commits_to`, `pushes` | the branch that confirming commits to, or null, and whether it is pushed |
| `etag` | of the text, as `GET …/spec` gives it |
| `job` | the last job since the daemon started, or null: `run_id`, `state` (`running`, `succeeded`, `failed`, `cancelled`), `step` (`graphify`, `code_map`, `read`), `skipped` (the steps without a result, when there is no code map), `started_at`, `error`, `notes`, and `kept`: the user wrote something meanwhile, so their text stayed |

`GET /api/projects/{name}` has `state`, `offered` and `described` in `context`. `has_spec` is false while a draft from the code waits. The job refuses to start while a run, planning or drafting is going, while the plan is being moved, and when the planner's agent isn't ready.

### Saving drafts together

`POST …/tickets/batch` takes `{"tickets": [...]}`: 1 to 3 items, each the [Add ticket](#adding-a-ticket) fields plus its `ref` (`D1` to `D3`, each once), whose `depends_on` may name the other items' refs. Under the same locks as Add ticket it gives the items the next ids in order (`D1` and `D2` become `T46` and `T47` after `T45`), rewrites the refs in `depends_on` to those ids, checks the whole set (unknown dependencies, cycles among the new tickets or through existing ones, empty "Done when") and writes every file or none. A refusal is 422 `validation_error` naming the item, like `tickets.1.depends_on`. Statuses follow Add ticket: `ready`, or `draft` while a draft plan waits. The answer is 201 with the new tickets in order (no ETags: read a ticket for its own).

### Ticket detail

`GET …/tickets/{id}` adds what the ticket drawer shows to the ticket:

| Field | Meaning |
| --- | --- |
| `run` | the ticket's latest run (as `GET …/runs/{id}` has it, without attempts): `status`, `reason` (why it is blocked), `policy.rules` (the merge-policy rules that fired), `pr_number`, `pr_url` |
| `attempts` | every attempt of the ticket across its runs, oldest first, each with its `run_id` |
| `git.branch`, `git.commits`, `git.diff_lines` | the ticket's local `feat/<id>-…` branch while it exists, its commits ahead of the default branch and the lines they change; null without a branch |
| `git.commit`, `git.commit_url`, `git.tag` | the squash commit on the default branch once merged, that commit on GitHub (with a GitHub remote) and the `ticket/<id>` tag |
| `git.pr_number`, `git.pr_url`, `git.pr_state` | the latest run's pull request; `pr_state` is `open` (waiting), `merged` or `closed` |
| `git.pr_checked_at` | when this daemon last checked the project's open pull requests (null before the first check since it started) |
| `acceptance` | the case file on the default branch: `path`, `text`, `cases` (how many), `error`, `declined` (`item`, `reason`) and `withdrawn` (`case`, `item`, `reason`): the cases that [won't run](gates.md#acceptance), as the file and the ticket are now; null without a file |
| `review_retries_left` | the latest run's review retries left: `limits.review_retries` minus those used since its last reset, [free rounds](run-loop.md#counting-retries) not counted (null without a run) |
| `judged` | the "Done when" items as they are judged, each `text`, `check`, `before` (the text the [block resolver](run-loop.md#the-block-resolver) replaced, else null), `result` (`met`, `not_met`, `not_checked`, or null before a review of this text) and `reason`; also after the merge. The texts are untrusted |
| `history`, `history_hidden` | what happened to the ticket over all its runs, oldest first ([run-loop.md](run-loop.md#what-happened-to-a-ticket)): the newest 100 entries, and how many older ones were left out. Each has `ts`, `run_id`, `attempt` (the run's latest at that time; null before the first), `kind`, `title` (the entry in one line) and `texts` (`label`, `text` of at most 2,000 characters). All of it is untrusted plain text: never render it as markdown or HTML |

### Ticket marks

`activity.marks` in the list says who stepped in, always in this order:

| Mark | When |
| --- | --- |
| `resolver` | the [block resolver](run-loop.md#the-block-resolver) changed the ticket or sent the implementer a note, in any run |
| `unverified` | it merged through the [`unverified_items`](run-loop.md#unverified-items) waiver |
| `unblocked` | a person unblocked it, in any run |
| `review_fixed` | the reviewer sent back an earlier attempt of the run that merged |

## Attempt reports

The files the run loop writes (`gates.json`, `review.json`, `diff.patch`) stay as they are; these routes reshape them. All text in them is untrusted.

`…/gates` (written when the gates step ends, rewritten when the gates rerun on merged code): `{"passed", "results": [...], "stopped"}`. One result per command, in run order: `name` (`install`, `lint`, `test`), `command`, `state` (`passed`, `failed`, `timed_out`, `skipped`; a program that couldn't start is `failed`), `duration_ms`, `output` (the trimmed output of a gate that didn't pass, at most 8,000 characters; empty when it passed), `first_failure_line` (index of the first failure line in `output`'s lines, or null), `truncated` (lines were cut from `output`, or the log hit its 20 MB cap). `stopped` is the implementer's outcome (`max_turns`, `timed_out`, `budget_exhausted`) when it stopped early and no gate ran; `results` is then empty.

`…/review` (written when the reviewer finishes): `{"verdict", "rule", "items": [...], "scope_findings": [...], "ignored": [...], "summary", "stopped", "product_problems": [...]}`. `verdict` is computed by SpoolHQ ([review](review.md#the-verdict)) and `rule` says why: `approved`, `changes_requested` or `needs_human`, null when the reviewer didn't finish (`stopped` says why). `items` are the ticket's "Done when" items in order: `text`, `result` (`met`, `not_met`, `not_checked`), `reason` (the reviewer's, or the gates' for an item they check), `evidence` (`file`, `location`; empty for an item the gates check) and `downgraded` (why SpoolHQ made the reviewer's answer `not_checked`, else null). `scope_findings` are `file` and `reason`; `product_problems` are [clashes with the rest of the product](review.md#product-problems): `kind` (`breaks`, `duplicates`, `contradicts`), `file`, `location`, `against` (`file`, `location`), `problem`, `fix`, `covered_by` (the ticket it was left for, else null), `weight` (`main`: sent back unless it was left; `edge`: else a [follow-up](review.md#follow-ups)) `when` (what someone does to run into it, or null) and `replaces_decision` (the [decision the ticket replaces](review.md#product-problems), then nothing is sent back, else null); the list is null for a review from before T120. `ignored` lists what was ignored in the reviewer's answer. `summary` is SpoolHQ's text when the answer could not be read (or the reviewer's, in a review from before T72).

`…/diff` (written at each attempt's commit; `git diff <base>...HEAD`): `{"files": [...], "truncated"}`. One entry per file in diff order: `path`, `old_path` (before a rename, else null), `status` (`added`, `modified`, `deleted`, `renamed`), `additions`, `deletions`, `binary`, `patch` (the hunks from the first `@@` line; empty for a binary or mode-only change) and `truncated`. A patch over 2,000 lines is cut there with `truncated: true` (the counts are the whole file's); the top-level `truncated` is true when any file was cut. Paths are unquoted from git's C-style quoting.

## Paged run history

`GET …/runs` returns runs newest first, `{"items": [...], "next_cursor": "..." | null}`. `limit` is 50 by default, at most 200 (400 `limit_too_large` above). Pass `next_cursor` back as `cursor` for the next page; it is `null` on the last page. The cursor is opaque (base64 of the last run's `started_at` and id); the next page holds the runs strictly older than it, so a run started while you page sorts before the cursor and never shows up twice.

`kind=ticket`, `kind=plan`, `kind=draft`, `kind=describe` or `kind=audit` keeps only those runs (anything else is 422), and repeating it keeps several kinds; the desktop's past-runs table asks for `ticket` and `describe`. Each item is the run as `GET …/runs/{run_id}` has it, without the attempt list but with these sums:

| Field | Meaning |
| --- | --- |
| `attempts` | how many attempts the run has (0 when it ended before its first) |
| `last_attempt` | the newest attempt's number (numbers count per ticket, so it can be higher than `attempts`), null without one; the one `…/events?attempt=` and the attempt reports take |
| `backend` | the newest attempt's backend, null without one |
| `tokens` | input plus output tokens of the attempts that reported no cost (subscription backends) |
| `cost_micro_usd` | the cost summed over the attempts that reported one (API-key backends), null when none did |

The outcome is `status` (with `reason`), the duration `ended_at − started_at`. A run that ends between two pages keeps its place: the order is by `started_at`, which never changes, so it is neither repeated nor skipped.

## Run events

`GET …/runs/{run_id}/events` returns `{"items": [...], "next_after": <seq> | null, "total": <count>}`; `total` counts every event of the run (of the attempt's window with `attempt=`) whatever `after` is, so a replay can show "Loading events… 1,200 of 3,400"; each item is the [WebSocket's envelope](#event-websocket). `after` (default 0) skips the events up to that `seq`; `limit` is 500 by default, at most 2,000 (400 `limit_too_large` above). Pass `next_after` back as `after` for the next page; it is null on the last page. With `attempt=N` (the attempt's number, as in the artifact URL) only that attempt's window comes back: from its `attempt.started` event until the next attempt's, with the run-level events in between (the integration, the end of the run), and for the run's first attempt everything from the run's start (the worktree). An unknown run or attempt is 404. The Run tab loads the current attempt this way, then subscribes with `since=` the last `seq` it loaded.

What a run records, by `type` (the `data` models are in the OpenAPI components):

| Type | `data` | |
| --- | --- | --- |
| `run.started`, `run.status`, `run.interrupted`, `run.phase` | `RunStartedData`, `RunStatusData` (`from`, `to`, `reason`, `reset_at`), `RunInterruptedData`, `RunPhaseData` (`phase`, `text`) | the run itself; `run.phase` is the line `spool run` prints |
| `step` | `StepData`: `step` (`worktree`, `implement`, `gates`, `review`, `policy`, `integrate`), `state` (`running`, `passed`, `failed`, `skipped`), `attempt`; while the gates run, `gate`, `command` and `done` (the gates finished so far: `name`, `command`, `status`, `duration_ms`) | each step starting and ending, and each gate starting (another `gates` `running` event); a retry starts again at `implement` with the next attempt number |
| `attempt.started`, `attempt.finished` | `AttemptStartedData` (`number`, `kind`, `backend`, `model`), `AttemptFinishedData` (`number`, `status`) | |
| `attempt.repair` | `command`, `status`, `files`, `refused`, `gates_passed` | SpoolHQ ran the project's `format` command on the attempt ([run loop](run-loop.md#failure-classes)) |
| `agent.started` | `AgentStartedData`: `role` (`planner`, `implementer`, `reviewer`), `model`, `effort` (the level asked for, null for the model's default) | an agent of the attempt started; older runs have none |
| `agent.message` | `text` (at most 20,000 characters) | the implementer's text |
| `agent.tool_call`, `agent.tool_result` | `id`, `name`, `input_summary` (JSON, cut to 2,000 characters); `id`, `text` (the first 200 lines), `lines` (how many it had), `is_error`, `missing_package` (a failed command's line saying a package couldn't be found or fetched, T128) | a result answers the call with the same `id`; the time between them is the call's duration |
| `agent.file_edit` | `path`, `added`, `removed` (lines, null when unknown) | |
| `agent.usage` | `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens` | per model message |
| `agent.denied` | `tool`, `input_summary`, `reason` | a tool call the policy refused |
| `agent.rate_limit`, `agent.warning` | `status`, `reset_at`; `text`, `line` | usage-limit notices; a line of output the parser skipped |
| `log`, `integrate`, `policy.decision` | `LogData`, `IntegrateData` (`commit`, `tag`, `pr`; `coverage`, `coverage_mark`, `coverage_mark_before` when measured; `withdrawn` when acceptance cases were), `PolicyDecisionData` | |
| `coverage.reset` | `coverage_mark` (null when cleared), `coverage_mark_before`, `reason` | a person ran `spool coverage reset` ([coverage](gates.md#coverage)) |

The `agent.*` events are the implementer's, recorded on its attempt; the reviewer's stream stays in the attempt's `transcript.jsonl` only. Agent and tool text is untrusted. Codex reports no tool results (its calls have no `agent.tool_result`).

## Event WebSocket

`ws://127.0.0.1:<port>/api/projects/{name}/events?since=<seq>`

**Auth.** A browser can't set headers on a WebSocket, and query strings end up in logs, so the client sends `{"type": "auth", "token": "..."}` as its first message, within 5 s. A wrong, missing or late token closes the socket with 4401 (compared with `hmac.compare_digest`). A client that disconnects before sending anything is not an auth failure: the daemon logs it at debug and closes nothing. Every close the daemon sends tolerates a client that has already gone (logged at debug with the path and the intended code), so neither case reaches the error log.

**Origin.** A browser's `Origin` must be one of `allowed_origins` (setting; default the Tauri webview origins `tauri://localhost`, `http://tauri.localhost`, `https://tauri.localhost` and Vite's `http://localhost:1420`); any other is refused before the handshake completes (403). No `Origin` (a non-browser client) is allowed; the token still applies.

**Messages.** One envelope per event:

```json
{"seq": 812, "run_id": 14, "attempt": 3, "ticket": "T04", "type": "attempt.started", "ts": "2026-11-01T09:00:00.000Z", "data": {"number": 3, "kind": "gate_retry", ...}}
```

`seq` is the event's id in the run log; it only grows. `attempt` is the attempt's number (as in the artifact URL), `ticket` the run's ticket (`plan` for a plan run), `data` the event's payload; its shape per type is in the OpenAPI components (`RunStatusData`, `RunPhaseData`, `AttemptStartedData`, …). Payload text is untrusted. When nothing happens for 20 s the daemon sends `{"type": "ping"}`.

**Starting from REST.** `GET /api/projects`, `GET /api/projects/{name}` and `GET …/runs/current` include `latest_seq`: the newest stored event's `seq` (0 if none), read before the rest of the answer. A client loads its state over REST, then subscribes with `since=latest_seq`: it gets no history it already has, and an event written between the two calls still arrives, since the replay covers everything after `since`. The full history of a past run is read with `GET …/runs/{run_id}` and its artifacts, never by subscribing from 0.

**Replay without gaps or duplicates.** The daemon subscribes to the project's event bus first (new events queue up), then sends the stored events with `seq > since` from SQLite, then the queue, skipping anything at or below the last `seq` it sent, then stays live. Reconnect with `since=<last seq you saw>` and you get exactly what you missed.

**Close codes.**

| Code | Why | Client |
| --- | --- | --- |
| 4401 | bad, missing or late auth | stop; check the token |
| 4404 | unknown project, or one that was just deleted | stop |
| 4408 `too_slow` | the client's queue (1,000 events) filled up | reconnect with `since` |
| 1001 | the daemon is shutting down | reconnect with backoff |
| 1008 / 403 | origin refused | stop |

**Threading rule.** The event bus calls its listener on whatever thread appended the event: the run loop's worker thread, a plan job's thread, or a request thread (approve, reject, unblock run in FastAPI's thread pool). The listener never awaits, blocks or touches the socket: it moves each event to the client's bounded `asyncio.Queue` with `loop.call_soon_threadsafe`, which works from any thread, the event loop's included. When a client's queue is full the daemon drops that client (4408) instead of waiting, so the run loop never waits on a client. `spool serve` closes the streams with 1001 when it is told to stop, before uvicorn's own shutdown would.

## TypeScript client

`just gen-api` dumps the schema without starting a server (`scripts/dump_openapi.py`) to `desktop/src/shared/api/openapi.json` and generates `schema.gen.ts` from it with `openapi-typescript`. `just lint` fails when either is stale: a pytest test compares the committed `openapi.json` with the daemon's, and `openapi-typescript --check` compares `schema.gen.ts`.

In `desktop/src/shared/api`:

- `api` (`http.ts`): an `openapi-fetch` client over `paths`. Each request goes through the Rust command `daemon_request`, which adds the token, so the token stays out of the webview. A non-2xx answer or a missing daemon rejects with a `DaemonError`; an API error is kind `api` with `code`, `message`, `field` and, for 412, `etag` and `current`.
- `subscribeEvents({ project, since, onStop }, onEvent)` (`events.ts`): the Rust command `events_subscribe` holds the socket. It sends the auth message, tracks the last `seq`, reconnects with `since` after a drop or a 4408 (backoff 0.5 s doubling to 10 s), stops on 4401, 4404 and 1008 (`onStop` gets the reason), and forwards each envelope over a Tauri channel. The returned function calls `events_unsubscribe`, which closes the socket with 1000. The token and the daemon URL never reach the webview.
