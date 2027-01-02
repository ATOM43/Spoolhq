# `project.yaml` reference

Each project's settings live in `~/spoolhq-projects/<name>/project.yaml` (see [Projects](architecture.md#projects)). `spool init` writes one with the defaults filled in; `spool project validate <name>` checks it.

Unknown keys are errors, so a typo never silently falls back to a default.

## Example

```yaml
name: sim-dashboard
repo: ~/code/sim-dashboard
default_branch: main
template:                         # set by spool init --template
  name: fastapi-react
  source: fastapi-react           # built-in name, local folder or git URL
  ref: 0.0.0                      # resolved commit (git), SpoolHQ version (built-in)
commands:
  install: just install
  lint: just lint
  test: just test
agents:
  default: claude-code-cli        # or codex-cli, claude-agent-sdk
  reviewer: codex-cli             # optional per-role override
  implementer: { backend: codex-cli, effort: high }  # its effort; without it, the model's default
  planner:                        # or a mapping, for the role's own model
    backend: default              # a backend name, or default (agents.default)
    model: claude-opus-x          # used instead of the backend's model
  backends:                       # optional: a custom endpoint and model per backend
    claude-code-cli: { base_url: http://localhost:11434, model: qwen3-coder }
  budget_per_ticket:
    usd: 5                        # API backends
    tokens: 2000000               # every backend, subscriptions included
limits:
  gate_retries: 3
  review_retries: 2
  max_reviews: 4                 # optional: most reviews of one ticket in a row
  max_usage_pause_h: 24          # optional: a later reset blocks instead of pausing
  max_overload_resumes: 3        # optional: automatic resumes after a provider overload
  max_resolutions: 2             # optional: times the block resolver may act on one ticket
merge_policy:
  max_diff_lines: 400                         # optional
  protected_paths_extra: ["infra/**"]         # optional: added to the default list
  new_dependencies: approve                   # optional: approve | allow
git:
  remote: https://github.com/<owner>/<repo>   # optional
tracker:
  kind: clickup                               # optional
  list_id: "<list id>"
  status_map:                                 # optional: SpoolHQ status → tracker status
    done: complete
  comment_on_runs: true                       # optional
context:
  max_chars: 120000                           # optional: the prompt's size budget
  progress_entries: 3                         # optional: newest PROGRESS.md entries in the prompt
  decisions_lines: 20                         # optional: newest DECISIONS.md lines in the prompt
  code_map_chars: 8000                        # optional: the Graphify code map's cap, 0 = off
  evidence_chars: 8000                        # optional: the planner's evidence block cap, 0 = off
  sample_data_dir: Inputs                     # optional: the repo folder of sample data
  ui_spec: true                               # optional: false = no design run before the planner
  ui_references_dir: docs/ui/references       # optional: the repo folder of UI screenshots
  max_ticket_lines: 2500                      # optional: the most changed lines of a planned ticket
notes:
  decision_areas: [general, api, data, ui, infra, testing]   # optional
gates:
  sandbox:                    # Linux: what the project's commands may do besides the defaults
    enabled: true
    network: []
    write_paths: []
    read_paths: []
  timeouts:                                   # optional, in seconds
    install: 600
    lint: 300
    test: 900
  max_file_lines: 500                         # optional: the file-size gate, 0 = off
  max_file_lines_exempt: ["**/*.lock", "**/*-lock.*", "**/*.min.*"]   # optional
  test_paths: ["**/tests/**", "**/test_*.py", "**/*_test.py", "**/*.test.*", "**/*.spec.*"]   # optional
  coverage_report: backend/coverage.xml       # optional: what the test command writes
  coverage_tolerance: 1.0                     # optional: points a ticket may be below the coverage mark
  coverage_window: 3                          # optional: the mark is the best of this many latest merges
  coverage_floor: 0                           # optional: the total no ticket may go below, 0 = none
  acceptance_dir: tests/acceptance            # default: the tickets' acceptance cases
  acceptance:
    start: just start                         # optional: overrides commands.start for the acceptance gate
    timeout_s: 300                            # default
  secret_scan_allow: []                       # optional: globs the secret scan skips
run:
  integration: local                          # local | hold
  unattended: false                           # optional: grant person-only pauses, run all carries on
  resolve_blocks: false                       # optional: an agent may edit acceptance criteria while you are away
  unattended_allow: []                        # optional: never-granted rules to grant anyway
  budget_tokens: 2000000                      # optional: weighted tokens per unattended run all
  budget_minutes: 240                         # optional: working minutes per unattended run all
```

## Fields

| Key | Required | Default | Rules |
| --- | --- | --- | --- |
| `name` | yes | | Slug: `^[a-z0-9][a-z0-9-]{0,62}$` (lowercase letters, digits, hyphens; 1–63 characters). Must match the project's folder name. |
| `repo` | yes | | Absolute path or a path starting with `~`. Must exist and be a git work tree. |
| `default_branch` | no | `main` | A branch name (not a revision such as `main~1` or `main@{0}`) that exists in `repo` (with at least one commit). |
| `plan` | no | `machine` | Where the plan lives: `machine`, or `repository` for `.spoolhq/` in the repository ([two files](#a-plan-in-the-repository-two-files)). Never written unless it is set. Creating a project sets it to `repository`, unless you choose the machine; without one there the project doesn't load: "plan: repository, but the default branch has no .spoolhq/ with a plan". |
| `template.name` | with `template` | | The template's `name` from its `spoolhq-template.yaml`. The whole `template` block is written by `spool init --template` ([templates](templates.md)). |
| `template.source` | with `template` | | What `--template` was given: a built-in name, a local folder or a git URL. |
| `template.ref` | no | | The resolved commit for a git template (or a local git work tree), SpoolHQ's version for a built-in; left out for a plain folder. |
| `commands.install` | no | | Non-empty command the gates run to install dependencies. It runs without a shell ([gates](gates.md#no-shell)): no `&&`, `\|\|`, `\|`, `;`, `>`, `<`, `` ` `` or `$(`; put anything longer in a justfile recipe. |
| `commands.lint` | no | | Non-empty lint command; same rules. |
| `commands.test` | no | | Non-empty test command; same rules. Without it the project can't run tickets, but it can be planned: an empty repository's plan [chooses the stack](planner.md#choosing-the-stack), and existing code gets [a ticket that sets the commands up](planner.md#existing-code-without-a-test-command), where SpoolHQ can do that. The planner ends every ticket's "Done when" with `` `<test command>` passes ``. |
| `commands.format`, `commands.format_check`, `commands.smoke`, `commands.start` | no | | Non-empty commands; same rules. `format_check` (or else, in the run loop only, `format`) is the [format gate](gates.md#format)'s command and `format` the formatting repair's; `smoke` is the [smoke gate](gates.md#smoke)'s; `start` (long-running) is checked by the template contract check. |
| `agents.default` | no | `claude-code-cli` | A known backend: `claude-code-cli`, `codex-cli` or `claude-agent-sdk` ([agents](agents.md#roles-and-backends)). |
| `agents.planner`, `agents.implementer`, `agents.reviewer` | no | `agents.default` | Per-role override: a backend name (same values as `agents.default`), or a mapping `{backend, model, effort}` with `backend` a name or `default` (the default when left out), `model` the role's own model and `effort` its effort level. `agents.planner` is the backend of the [planner](planner.md). `spool agents --project <name>` shows what each role uses. |
| `agents.<role>.model` | no | | The role's model, used instead of its backend's: two roles on one backend can use different models. A model name is 1 to 100 characters from `A–Z a–z 0–9 . _ : / @ -` and doesn't start with `-`. A role written from the app is a mapping only when it has a model, an effort or an endpoint. |
| `agents.<role>.effort` | no | the model's default | How much the role's model thinks: `low`, `medium`, `high`, `xhigh` or `max` on `claude-code-cli` and `claude-agent-sdk`; `low`, `medium`, `high` or `xhigh` on `codex-cli`. Not with a named endpoint or a `base_url` ([agents](agents.md#roles-and-backends)). |
| `agents.backends.<backend>.base_url` | no | | Custom endpoint for that backend, e.g. a local [Ollama](agents.md#local-models-with-ollama). http or https; plain http only for `localhost`, `127.0.0.1` and `::1`; no username or password. A remote one needs its own token ([agents](agents.md#a-custom-endpoint-never-gets-your-login)). |
| `agents.backends.<backend>.model` | no | | That backend's model for roles without their own; without it, the backend's own default. `claude-code-cli` has none: a role on it with neither model refuses to start ([agents](agents.md#roles-and-backends)). Same rules as `agents.<role>.model`. |
| `agents.budget_per_ticket.usd` | no | | Positive number: spending cap per ticket for API backends. |
| `agents.budget_per_ticket.tokens` | no | | Positive whole number: cap on weighted tokens per ticket for every backend, subscriptions included, checked before each attempt; also under Limits on the Settings tab; one plan generation (both attempts) counts as one ticket. Weighted tokens = input + output + cache writes + cache reads × 0.1, since cache reads cost a tenth of fresh input. T29, for example, used about 2.2M raw tokens (2.1M of them cache reads) but about 300k weighted. `spool runs show` lists the raw numbers and the weighted total. |
| `limits.gate_retries` | no | `3` | Whole number from 0 to 10. This and the next two, and `max_resolutions`, are also under Limits on the project's Settings tab. |
| `limits.review_retries` | no | `2` | Whole number from 0 to 10. A round that solved everything asked before is free ([run loop](run-loop.md#counting-retries)). |
| `limits.max_reviews` | no | `4` | Whole number from 1 to 10. The most reviews of one ticket since a person or the resolver last acted, free rounds included; never fewer than `1 + review_retries`. |
| `limits.max_usage_pause_h` | no | `24` | Whole number from 1 to 720. A usage limit resetting further out blocks the ticket, naming the reset time, instead of pausing ([run loop](run-loop.md)). |
| `limits.max_overload_resumes` | no | `3` | Whole number from 0 to 10. Provider overloads in a row the run resumes from by itself before it waits for a person ([run loop](run-loop.md#provider-overload)). |
| `limits.max_resolutions` | no | `2` | Whole number from 0 to 3. How many times the [block resolver](run-loop.md#the-block-resolver) may act on one ticket, work sent back included, over all its runs. |
| `merge_policy.max_diff_lines` | no | `400` | Whole number from 10 to 100,000. A squash diff with more added plus removed lines (lockfiles not counted) needs a person ([merge policy](merge-policy.md)). |
| `merge_policy.protected_paths` | no | the [default list](merge-policy.md#protected-paths) | List of repo-relative patterns (`**` spans folders); replaces the default. A ticket touching a match needs a person. Absolute patterns, `..` folders and empty ones are refused. |
| `merge_policy.protected_paths_extra` | no | `[]` | Patterns added to `protected_paths`; same rules. |
| `merge_policy.new_dependencies` | no | `approve` | `approve`: a ticket adding a dependency name to a manifest needs a person ([new dependencies](merge-policy.md#new-dependencies)); `allow` turns the rule off. |
| `git.remote` | no | | A GitHub URL: `https://github.com/<owner>/<repo>` (optionally ending in `.git`) or `git@github.com:<owner>/<repo>.git`. The owner is 1–39 letters, digits or hyphens; the repository is 1–100 letters, digits, `.`, `_` or `-`; neither may start with `-` or `.`. With it, approved tickets are delivered to GitHub ([GitHub delivery](github.md)); without it, they merge locally and nothing is pushed. Only you set it: SpoolHQ never takes it from the repo's origin and never changes a saved one. A repo whose own `pushurl` points elsewhere [blocks the push](github.md#a-push-url-that-points-elsewhere-blocks-pushing). |
| `context.max_chars` | no | `120000` | Whole number from 20,000 to 2,000,000: the most characters the implementer's prompt may have ([context](context.md)). |
| `context.progress_entries` | no | `3` | Whole number from 1 to 1,000: how many of the newest `PROGRESS.md` entries the implementer's prompt includes. |
| `context.decisions_lines` | no | `20` | Whole number from 1 to 10,000: how many of the newest non-blank `DECISIONS.md` lines the implementer's prompt includes. |
| `context.code_map_chars` | no | `8000` | Whole number from 0 to 100,000: the cap on the Graphify code map in the implementer's and planner's prompts; `0` leaves it out and never downloads or runs Graphify ([code graph](codegraph.md)). |
| `context.evidence_chars` | no | `8000` | Whole number from 0 to 100,000: the cap on the planner's evidence block ([planner](planner.md#inputs)); `0` leaves it out. |
| `context.sample_data_dir` | no | none | A repo-relative folder without `..`: the project's sample data, which the planner inventories. Set from a template's `sample_data`. Without it, the data folders that the spec names are used ([planner](planner.md#the-sample-data)). |
| `context.ui_spec` | no | `true` | `false` skips the [design run](planner.md#the-design-run) that writes the UI spec before the planner, for a project that never has a UI. Tickets then get [no UI spec](ui-spec.md#what-a-ticket-gets) either. |
| `context.ui_references_dir` | no | `docs/ui/references` | A repo-relative folder without `..`: the screenshots (PNG or JPEG, at most 20, subfolders included) the design run sees. A missing folder means no images. |
| `context.max_ticket_lines` | no | `2500` | Whole number from 200 to 5,000: the most changed lines a planned ticket should have, without tests, lockfiles and generated files. The planner is told it and [asked once](planner.md#warnings-about-size-deletions-and-commands) about a ticket above it. It is no limit for the finished change: `merge_policy.max_diff_lines` says when a person is asked. |
| `notes.decision_areas` | no | `[general, api, data, ui, infra, testing]` | 1 to 30 unique names, each 1–40 lowercase letters, digits or hyphens, starting with a letter or digit. The implementer picks one per decision; each area is a file `docs/decisions/<area>.md`, or `docs/spoolhq/decisions/<area>.md` in a repo with its own notes ([notes files](integration.md#notes-files)). |
| `gates.smoke.enabled` | no | `true` | `false` records the smoke gate as `skipped` without running it. |
| `gates.smoke.timeout_s` | no | `300` | Whole number of seconds from 1 to 7,200; past it the smoke gate fails. |
| `gates.smoke.ui_report` | no | `false` | `true` says that `commands.smoke` reports on the UI's pages; the `ui_shell` gate then fails when smoke passes without a usable report ([pages and the app shell](gates.md#pages-and-the-app-shell)). Set from a template's `ui_report`. |
| `gates.timeouts.install`, `gates.timeouts.lint`, `gates.timeouts.test` | no | `600`, `300`, `900` | Whole number of seconds from 10 to 7,200. When it passes, the gate's whole process tree is stopped ([gates](gates.md#timeouts)). |
| `gates.sandbox.enabled` | no | `true` | `false` runs the project's commands without the [sandbox](gates.md#sandbox) on Linux, with your own file access; every run says so. |
| `gates.sandbox.network` | no | `[]` | Gates that get the network besides `install`: any of `lint`, `format`, `test`, `smoke`. |
| `gates.sandbox.write_paths` | no | `[]` | Folders the commands may also write. Absolute or starting with `~/`; not `/`, your home folder, or anything overlapping the SpoolHQ home or a denied path. |
| `gates.sandbox.read_paths` | no | `[]` | Denied paths the commands may read after all, such as `~/.npmrc`. Absolute or starting with `~/`; nothing overlapping the SpoolHQ home. The code the agent wrote can read them too. |
| `gates.max_file_lines` | no | `500` | Whole number from 0 to 1,000,000: no text file a ticket adds or changes may end up longer, unless it was already longer before the ticket and didn't grow ([file size](gates.md#file-size)). `0` turns the gate off. |
| `gates.max_file_lines_exempt` | no | `["**/*.lock", "**/*-lock.*", "**/*.min.*"]` | Repo-relative globs the file-size gate skips (lockfiles and minified files by default); replaces the default list, so repeat what you want to keep. `**/` also matches at the top level. |
| `gates.test_paths` | no | `["**/tests/**", "**/test_*.py", "**/*_test.py", "**/*.test.*", "**/*.spec.*"]` | Repo-relative globs naming test files, for the [test guard](gates.md#test-guard); replaces the default list. |
| `gates.acceptance_dir` | no | `tests/acceptance` | Where each ticket's acceptance cases live, `<ticket>.yaml`; the implementer may not change anything under it ([acceptance](gates.md#acceptance)). Set from a template's `acceptance_dir`. |
| `gates.acceptance.start` | no | none | A start command for the acceptance gate's HTTP cases, given a free port as its last argument; overrides `commands.start`, for a repo with no template. |
| `gates.acceptance.timeout_s` | no | 300 | 1 to 7,200 seconds for the whole acceptance gate. |
| `gates.coverage_report` | no | none | The coverage report the test command writes, repo-relative (Cobertura XML or a JSON summary with a total). Set: the test guard checks the total against the next three settings ([coverage](gates.md#coverage)). |
| `gates.coverage_tolerance` | no | `1.0` | Number from 0 to 100: how many percentage points below the project's high-water mark a ticket's total may be; `0` fails any drop. |
| `gates.coverage_window` | no | `3` | Whole number from 1 to 1000: the high-water mark is the highest total among this many of the latest merges; `1` is the last merge's ([coverage](gates.md#coverage)). |
| `gates.coverage_floor` | no | `0` | Number from 0 to 100: the total no ticket may go below, whatever the tolerance; `0` is no floor. |
| `gates.secret_scan_allow` | no | `[]` | Repo-relative globs the [secret scan](gates.md#secret-scan) skips, such as test fixtures with fake keys. |
| `run.integration` | no | `local` | `local` merges each approved ticket into the default branch as one commit ([integration](integration.md)); `hold` keeps every ticket in `awaiting_approval` until `spool run approve` (the merge policy's `hold_mode` rule). |
| `run.unattended` | no | `false` | `true` grants the pauses that only ask a person (`review_required`, `diff_size`) and makes `run all` carry on past a blocked ticket, ending with a summary ([unattended mode](run-loop.md#unattended-mode)). |
| `run.resolve_blocks` | no | `false` | Allows an agent to edit this project's acceptance criteria while you are away: with `run.unattended`, a blocked ticket goes to the [block resolver](run-loop.md#the-block-resolver) first. No effect without `run.unattended`. |
| `run.unattended_allow` | no | `[]` | Never-granted rules unattended mode may grant anyway, each named: `protected_paths`, `new_dependencies`, `needs_human`, `unanchored_criteria`, `resolver_touched` (merge tickets the [block resolver](run-loop.md#the-block-resolver) changed; without it they wait for you), `unverified_items` (merge tickets with [items the review couldn't verify](run-loop.md#unverified-items) when nothing else is wrong; without it they block). Any other name fails validation; `secret_scan`, `test_guard` and `repo_safety` fail with `run.unattended_allow: … block in every mode and cannot be listed here; waiving a gate is a change to the gate, not a run setting`. |
| `run.budget_tokens` | no | none | Weighted tokens one unattended `run all` may spend; counted across every resume; reaching it pauses the run, and raising it lets a resume continue. At least 1. |
| `run.budget_minutes` | no | none | Minutes one unattended `run all` may work (paused time not counted); reaching it pauses the run like `budget_tokens`. At least 1. |
| `tracker` | no | none | One-way sync of tickets to an issue tracker ([tracker sync](tracker.md)). Without it nothing is synced. |
| `tracker.kind` | no | `clickup` | The adapter; only `clickup` for now. |
| `tracker.list_id` | when `tracker` is set | | Non-empty string; quote it (`"901"`) if it is all digits. |
| `tracker.status_map.<status>` | no | `to do` for `draft` and `ready`, `in progress` for `running`, `awaiting_approval` and `blocked`, `complete` for `done` | The tracker status each ticket status shows as, compared case-insensitively; the list must have it ([status map](tracker.md#status-map)). |
| `tracker.comment_on_runs` | no | `true` | Comment on the ticket's task when a run ends: outcome, attempts, usage and the PR or commit. |

`spool init` and the app's Open project write the commands you give, after running each once ([creation job](api.md#creating-a-project)); an empty repo may start with none; approving its first plan then writes the commands, `template`, coverage settings and acceptance folder of the [template it chose](planner.md#choosing-the-stack), and leaves what you set, or the six fixed `just` commands of [a new stack](planner.md#a-new-stack). Approving a plan for existing code adds those of `install`, `lint`, `test` and `lock` that [are missing](planner.md#existing-code-without-a-test-command). With `--template`, they default to the template's `spoolhq-template.yaml`, and the template's description is saved next to `project.yaml` as `TEMPLATE.md`, which the [planner](planner.md) reads.

### Defaults for new projects

`[agents]` in the SpoolHQ home's `config.toml` holds the backend and model a new project starts with, both optional; the app has them under Settings → Agents:

```toml
[agents]
default_backend = "claude-code-cli"
default_model = "claude-opus-5-6"
```

`spool init` and Open project copy them into `agents.default` and `agents.backends.<backend>.model`; a model without a backend goes to `claude-code-cli`. Changing them later changes no existing project. A project without a model says so in the app before anything is started, and **Use my default** writes them into its file.

## Errors

Every problem is reported at once, one line each, as `project.yaml: <dotted.path>: <message>`. List items are shown with their index, as in `merge_policy.protected_paths[1]`.

| Problem | Message |
| --- | --- |
| A required key is missing | `project.yaml: tracker.list_id: field required` |
| Unknown key | `project.yaml: limits.gate_retires: unknown key (did you mean 'gate_retries'?)` |
| Bad name | `project.yaml: name: must be 1-63 lowercase letters, digits or hyphens, starting with a letter or digit` |
| Name differs from the folder | `project.yaml: name: 'other' does not match the project folder name 'demo'` |
| Repo path is relative | `project.yaml: repo: must be an absolute path (or start with ~), got 'code/app'` |
| Repo path missing | `project.yaml: repo: path does not exist: /home/me/code/app` |
| Not a git repository | `project.yaml: repo: not a git work tree: /home/me/code/app` |
| Not a branch name | `project.yaml: default_branch: 'main~1' is not a valid branch name` |
| Branch missing | `project.yaml: default_branch: branch 'develop' not found in /home/me/code/app` |
| git not installed | `project.yaml: repo: git was not found on PATH` |
| Bad remote | `project.yaml: git.remote: not a GitHub URL` |
| Unknown backend | `project.yaml: agents.default: unknown backend 'copilot'; expected one of: claude-code-cli, codex-cli, claude-agent-sdk` |
| Plain http to another host | `project.yaml: agents.backends.claude-code-cli.base_url: 'http://example.com': plain http is allowed only for localhost; use https` |
| Credentials in the URL | `project.yaml: agents.backends.claude-code-cli.base_url: must not contain a username or password` |
| Bad model name | `project.yaml: agents.planner.model: must be 1 to 100 characters from A-Z a-z 0-9 . _ : / @ - and not start with -` |
| Level the backend lacks | `project.yaml: agents.reviewer.effort: codex-cli has no level 'max'; use low, medium, high or xhigh` |
| Effort with a custom endpoint | `project.yaml: agents.reviewer.effort: a custom endpoint takes no effort level; remove it` |
| Budget not positive | `project.yaml: agents.budget_per_ticket.usd: must be greater than 0` |
| Retries out of range | `project.yaml: limits.gate_retries: must be at most 10` (or `must be at least 0`) |
| Empty command | `project.yaml: commands.lint: must not be empty` |
| Shell syntax in a command | `project.yaml: commands.test: shell syntax isn't supported; put it in a justfile recipe` |
| Unclosed quote in a command | `project.yaml: commands.test: can't be split into arguments: No closing quotation` |
| Unknown integration mode | `project.yaml: run.integration: must be one of 'local' or 'hold'` |
| Sandbox path that isn't allowed | `project.yaml: gates.sandbox.write_paths: '~/.ssh' overlaps ~/.ssh, which gates may not read` (or `must be an absolute path or start with ~/, got 'data'`, `must not be the home folder, got '~/'`, `… overlaps the SpoolHQ home …, which holds its token`) |
| Gate timeout out of range | `project.yaml: gates.timeouts.test: must be at least 10` (or `must be at most 7200`) |
| Wrong type | `project.yaml: limits.gate_retries: input should be a valid integer, unable to parse string as an integer` |
| YAML syntax error | `project.yaml: line 3, column 1: expected the node content, but found '<stream end>'` |
| Duplicate key | `project.yaml: line 2, column 1: found duplicate key "name" with value "again" (original value: "demo")` |

`spool init` and `POST /api/projects` check the request first and report the first problem with its request field, for example `error: repo_path: Not a git repository` ([creating a project](api.md#creating-a-project)). They create nothing unless every check passes.

## A plan in the repository: two files

A new project's plan goes into the repository as the last step of its creation, in one commit, `docs: add SpoolHQ's plan`. `spool init --plan machine` keeps it in the workspace, for a repository that isn't yours. If the commit can't be made or pushed, the project stays with its plan on the machine and `spool init` says why. The app keeps it on the machine for now. [Moving the plan](#moving-the-plan) changes the place later.

With `plan: repository`, two files make up the settings. What everyone shares is in `.spoolhq/project.yaml` in the repository; what names something on this machine, loosens its safety or sends data somewhere stays in the workspace's `project.yaml`:

| In the repository (`.spoolhq/project.yaml`) | Only on the machine (the workspace's `project.yaml`) |
| --- | --- |
| `template`, `commands`, `limits`, `merge_policy`, `context`, `notes`, and `gates` without `sandbox` | `name`, `repo`, `default_branch`, `plan`, `agents`, `run`, `git`, `tracker`, `gates.sandbox` |

The list is `SHARED_KEYS` and `LOCAL_KEYS` in `services/projects/model.py`; a test fails when a new setting is in neither.

- A key in the wrong file is an error, never ignored: `.spoolhq/project.yaml: agents: belongs only on this machine`, or `project.yaml: limits: belongs in the repository's .spoolhq/project.yaml`. The problems of both files are listed together.
- The shared file and `CONTEXT.md` are read from the commit at the tip of `default_branch`. An uncommitted edit, another checked-out branch or an agent's worktree changes nothing. Without a file, its defaults hold.
- The texts are untrusted. A link, a submodule, a file over 1 MB and text that isn't UTF-8 are refused with their path, for example `.spoolhq/CONTEXT.md: is a link, and links are not followed`. A `.spoolhq/` with more than 2,000 files or 50 MB, files that SpoolHQ doesn't read included, is refused as a whole before any content is read: `.spoolhq/: has 2,001 files, at most 2,000`. The shared file may not use YAML aliases.
- Saving puts each setting where it belongs: the local ones in the workspace's file, the shared ones in one commit, `docs: edit the shared settings`. The shared ones go first, and if they can't be committed, nothing is saved. Comments, key order and line endings of the shared file stay. `plan` itself doesn't change with a save; [moving the plan](#moving-the-plan) does that.
- The spec is a draft in the workspace's `CONTEXT.md` until the first approval commits it. After that, saving it is one commit, `docs: edit the spec`.
- `TEMPLATE.md` and `setup.json` are read from `.spoolhq/` too, under the same rules. A damaged one stops only what needs it: a damaged `setup.json` gives no ticket special rules.
- How a change is committed, and what refuses it, is in [Changing the plan](#changing-the-plan).
- Approved [feature briefs](ticket-format.md#feature-briefs) are read from `.spoolhq/features/` and [bug reports](ticket-format.md#bug-reports) from `.spoolhq/bugs/`, under the same rules; a damaged one fails only itself.
- Approved tickets come from the same commit, their status from this machine ([ticket format](ticket-format.md#a-plan-in-the-repository)).

### Confirming the commands

Whoever can push to the repository writes its commands, so nothing of the project runs before you have seen them on this machine: no command, gate or agent, whether you start it or SpoolHQ does. Reading, editing, saving settings and approving a plan work; approving then writes no acceptance cases, and each ticket writes its own when it runs.

- **What is confirmed**: the values that take effect of `commands`, `gates` (without `sandbox`), `merge_policy` and `limits`, defaults included, and the content of `setup.json`. A comment, the order of keys, a default that is written out, `context`, `notes` and `template` never ask. An update of SpoolHQ that adds such a setting or changes a default does.
- **Where**: the project's page in the app, or `spool project confirm <name>`. The first time it shows every value that is set, after that only what changed, before and after. A line break, a direction character or anything else that can't be seen is written out, like `\u{202e}`. Without a terminal the command prints the values and a hash, and `--hash <hash>` confirms exactly those.
- **It is about what you saw.** If the repository has other values by then: "The repository has other values by now. Check the new ones".
- **It is kept** in `<workspace>/.spoolhq/confirmed.json`, with the values and their hash. A missing or damaged file means not confirmed. Nothing in the repository, no setting and no agent can give it.
- **Your own changes** in SpoolHQ (shared settings, a plan that brings its stack) count as confirmed when what was there before was. Anyone else's ask again. While others still wait, saving a command confirms that command and nothing else.
- **During a run** it is checked again for each next ticket, against the commit that ticket will use; the ticket that is running keeps the settings it started with ([run loop](run-loop.md#commands-that-arent-confirmed)).

In code there is one way to get settings for running something, `settings_to_run` in `services/projects`; `load_project` is for everything else.

### Checking the commands

Install, lint and test can be checked on their own, before a ticket changes anything: as the last step of opening existing code, and with **Check** in the project's Settings or **Check again** ([API](api.md#checking-the-stack-commands)). They run on the last commit in a temporary copy.

What fails is kept in `<workspace>/.spoolhq/commands-check.json`, only on this machine, since an output may hold secrets: per command its text, the status, the commit, the time and the last 4,000 characters of output. An entry counts only while the project's command has the same text. It goes when that command passes a check, or when a ticket is merged after its gate of that name passed with it. While there is one, the project's page says so, and starting a run with a failing test command asks first. The API doesn't refuse it.

### Opening a repository that has a plan

`spool init <name> --repo <path>` opens it with that plan when the checked-out branch has `.spoolhq/project.yaml`. The workspace gets only this machine's settings and `plan: repository`; nothing runs. `--remote` and `--clickup-list` work as always. An option for a shared setting is refused by name: `--test: this repository's SpoolHQ plan sets that`. A plan that doesn't load creates nothing. `POST /api/projects` does the same with [`source: "plan"`](api.md#creating-a-project). In the app, **Open project** does it when that folder is chosen.

### Changing the plan

Every change to `.spoolhq/` goes through one function, `change_plan` in `services/projects/change.py`. It makes one commit on the default branch, and with `git.remote` that commit is [pushed first](github.md#spoolhqs-own-commits).

- **Checked first.** The commit is read back before the branch moves: the limits, UTF-8, the settings and every changed ticket. A plan that SpoolHQ couldn't load is never committed: `SpoolHQ couldn't read the changed plan again: .spoolhq/: has 2,001 files, at most 2,000`.
- **Nobody's change is lost.** The change is worked out again for every new state of the branch. If someone else changed the same file since you opened it: `.spoolhq/tickets/T04-x.md was changed in the repository meanwhile; reload it`. A change to another file is no problem.
- **All or nothing.** Uncommitted changes in the checkout, a protected branch, a failed push and a branch that moved three times are refused with git's or SpoolHQ's message, and files, index, commits, drafts and state stay as they were. Without a change there is no commit.
- **The message** is one of `docs: approve T04 to T09`, `docs: approve T04 to T09 for F01`, `docs: edit T04`, `docs: edit the spec` and `docs: edit the shared settings`. It never holds text from a ticket, the spec or a setting.

Agents [can't change the folder](run-loop.md#the-plan-in-the-repository), in any project.

### Moving the plan

There are two ways, and both do the same:

- **In the app**: the project's Settings tab, "Where the plan is", with **Move into the repository…** or **Move to this machine…**.
- **With the command**: `spool project move-plan <name> --to repository` puts the plan of a project into its repository, and `--to machine` takes it back. `--yes` skips the question. It works with and without a running daemon.

Each shows the files, says what the commit does and who can read it, and asks. If it can't be done now, it says why.

- **Into the repository** is one commit, `docs: move SpoolHQ's plan into the repository`: the approved tickets without their status and tracker reference, the briefs of approved features and bugs, the spec unless it is the starter text, the shared settings, `TEMPLATE.md` and `setup.json`. Drafts, a starter spec and every local setting stay on this machine; so does a comment that holds a local setting, like `# agents:`. Your commands stay confirmed.
- **Done tickets keep their proof.** One without a tag or a note in the branch's history gets its tag, if the run log knows its commit, or a progress note: "Finished before the plan moved into the repository on 2027-01-02".
- **Back to the machine** is one commit, `docs: move SpoolHQ's plan out of the repository`, that removes everything in `.spoolhq/`. Status and tracker references go back into the tickets.
- **It is refused**, with nothing changed and what to do about it, while a run, planning or drafting is going on, when a ticket is `running` or `awaiting_approval`, when a file of the plan can't be read, when the checkout isn't clean, when the remote can't be reached or refuses the push, when the repository already has a `.spoolhq/`, and when your own draft of the spec would be overwritten. Nothing starts in the project while the plan moves.
- **If it is cut short**, the project loads and nothing of it runs: `The move of the plan isn't finished. Move it again first: …`. The daemon finishes it when it starts, and so do the same command and **Move again** at the top of the project's page in the app. What you edited since then is committed on top, as `docs: edit SpoolHQ's plan`. A file that someone else changed stops the move and is named.
- **A copy** of the plan as it was before the last move is in `<workspace>/.spoolhq/before-move/`.

### A plan that stayed on this machine

When the plan can't be put into the repository while a project is opened or created, for example because of uncommitted changes, the project is made all the same and its plan stays on this machine. Why is kept in `<workspace>/.spoolhq/plan-stayed.json`, never in `project.yaml` or the repository. The project's page then has one line under the header, with **Move it into the repository…** and a button that dismisses it. The file goes for good when the plan is moved into the repository, from the app or with the command, or when the line is dismissed. A damaged file counts as none. Choosing the machine on purpose writes none.
- **When someone else moved it out**, the project says so: `The plan is no longer in the repository. To keep working with it on this machine: spool project move-plan <name> --to machine`. In the app the button is **Keep a copy on this machine…**. That takes the plan from the last commit that had it and commits nothing. Commands you hadn't confirmed still ask first.
- **After there and back** the files are the same, byte for byte, with these exceptions, whose values stay the same: quotes and comments on the `status` and `tracker_ref` lines, and the place of such a line where SpoolHQ wouldn't write it; the order of settings that aren't in SpoolHQ's order; `plan: machine` when it was written out; the place of a comment that holds a local setting; and line endings, if the repository's git settings change them. Settings in one `{...}` are written anew, and with YAML aliases the comments of the shared ones are lost.
- **If your CI checks or formats every file**, exclude `.spoolhq/` there. A ticket's worktree [doesn't show it](run-loop.md#the-plan-in-the-repository).

## How the file is read and written

- The file is parsed with ruamel.yaml's round-trip loader, which never constructs Python objects: a tag such as `!!python/object` is plain data and fails validation.
- When SpoolHQ saves the file, it rewrites only values that changed. Comments, key order and quoting are kept, and settings you left out stay out.
- Saves are atomic (temp file and rename), so a crash never leaves a half-written file.
