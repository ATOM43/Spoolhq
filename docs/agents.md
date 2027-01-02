# Agents

A coding agent implements one ticket in its own worktree. SpoolHQ talks to agents through one interface, `AgentRunner`, so the run loop ([run-loop.md](run-loop.md)) does not care which backend is behind it. The first backend, `claude-code-cli`, drives the user's own installed `claude` CLI, so a Claude subscription is enough; there is no API key to manage. The second, `codex-cli`, drives the user's own `codex` the same way ([Codex CLI](#codex-cli-codex-cli)). The third, `claude-agent-sdk`, is for users with an Anthropic API key instead of a subscription ([Claude Agent SDK](#claude-agent-sdk-claude-agent-sdk)).

This is the security core of SpoolHQ: the agent must not be able to touch anything outside its worktree. SpoolHQ does not enforce that itself. Claude Code does, in four layers that SpoolHQ configures and then checks took effect; for Codex, its OS sandbox does, under a permission profile SpoolHQ writes for each run, and SpoolHQ refuses any part of the policy Codex can't enforce.

The code is `services/agents/`: the policy, budget, events and result in `model.py`, the interface in `runner.py`, the stream parser in `claude_stream.py`, the Claude Code adapter in `claude_cli.py`, with its command line, settings and environment in `claude_config.py`, the process handling both CLI adapters share in `process.py`, the Codex CLI adapter in `codex_cli.py`, `codex_config.py` and `codex_stream.py`, the Agent SDK adapter in `agent_sdk.py` (key, policy hook, runner) and `agent_sdk_stream.py` (its transport and run loop), the custom-endpoint token in `endpoint.py`, the reference images in `images.py`, the fake runner in `fake.py` and the backend registry in `backends.py`. It imports no other service package (an import-linter contract checks this); callers pass plain values in.

## The interface

```python
class AgentRunner(Protocol):
    name: str
    def detect(self) -> BackendInfo: ...
    def run(prompt, policy, budget, *, model=None, on_event, on_raw=None,
            cancel: threading.Event) -> RunResult: ...
```

- `detect()` says whether the backend is installed (and its version), logged in (auth method and billing: `subscription`, `api` or `unknown`) and able to enforce the policy, or why not (`reason`).
- `run()` calls `detect()` first and raises `BackendUnavailableError(reason)` when the backend isn't installed, isn't logged in or can't enforce the policy. `PolicyError` means the policy itself is unacceptable (a bad stack command, a worktree that overlaps the home folder). Everything that happens once the agent started is reported in the result's `outcome`; `run()` does not raise for it.
- `on_event(event)` gets the normalised events in order; `on_raw(dict)` gets every raw stream message, so T13 can write `transcript.jsonl` through the run log. Both run on the calling thread, never concurrently.
- `AgentPolicy.for_worktree(worktree, commands, home)` builds the policy from the absolute worktree path, `project.yaml`'s `commands` and the SpoolHQ home folder. `Budget(max_turns, max_usd, max_tokens, timeout_s=1800)` limits the run. The implementer gets 250 turns and 5,400 s per attempt, the [reviewer](review.md) 60 turns and 1,800 s.

### Events

All are frozen dataclasses with a `kind`:

| Event | Fields | When |
| --- | --- | --- |
| `Started` | `model`, `tools`, `backend_version`, `effort` | Claude Code's `init` passed the checks below. `effort` is the level asked for, or `None` for the model's default. |
| `Message` | `text` | The agent wrote text. |
| `ToolCall` | `id`, `name`, `input_summary` | The agent called a tool; the input as JSON, cut to 2,000 characters. |
| `FileEdit` | `path` | An `Edit`, `Write`, `MultiEdit` or `NotebookEdit` inside the worktree succeeded; relative, `/`-separated. |
| `Usage` | `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_creation_tokens` | Each new assistant message (counted once per message id). |
| `PermissionDenied` | `tool`, `input_summary`, `reason` | A tool call was refused. Also logged as a warning. |
| `RateLimit` | `status`, `reset_at` | A `rate_limit_event` (`allowed`, `allowed_warning`, `rejected`), or `retrying` for an API retry on a rate limit. |

### Outcomes and the result

`RunResult` has `outcome`, `summary` (the final text; a longer one keeps its last 16,000 characters after a `[… 6,000 characters cut …]` line, so the closing `<run-note>` block survives), `files_changed` (sorted, deduplicated, relative), `input_tokens`, `output_tokens`, `cost_micro_usd`, `reset_at`, `denials`, `num_turns`, `backend`, `backend_version`, `model`, `error` and `debug` (counters such as `unknown_events`).

| Outcome | From |
| --- | --- |
| `completed` | `result` with subtype `success` and no error. |
| `max_turns` | subtype `error_max_turns`. |
| `budget_exhausted` | subtype `error_max_budget_usd`, or the runner's token count went over `max_tokens`. |
| `usage_limited` | a result error matching `usage limit` (optionally `…|<epoch seconds>`); a 429 result (`api_error_status`) after a rejected `rate_limit_event` or an assistant message with `error: "rate_limit"`; or a stream that ends on one of those without a result. An earlier limit signal alone never makes a later, unrelated failure a usage limit. A rejected `rate_limit_event` carrying a known entitlement `errorCode` (only `credits_required` so far) means the account cannot use the model: outcome `error` naming the model and `agents.backends.claude-code-cli.model` (T81). An unknown code is still a usage limit, logged as a warning so it can be classified. `reset_at` is the reset time, or `None`. |
| `timed_out` | `timeout_s` passed. |
| `cancelled` | the `cancel` event was set. |
| `error` | anything else; `error` holds the text and the last 50 lines of stderr. A policy check failing gives `policy not enforced: …`. |

## Roles and backends

`project.yaml` picks a backend per role: `agents.planner`, `agents.implementer` and `agents.reviewer`, each falling back to `agents.default` ([project.yaml](project-yaml.md)). `backends.py` holds the registry from backend name to adapter factory; it knows `claude-code-cli`, `codex-cli` and `claude-agent-sdk` (tests add fakes). An unknown name is refused when `project.yaml` loads, naming the field.

A role can also be a mapping with its own model, so two roles on one backend can use different models (a larger model for the planner, a smaller one for the implementer, both through Claude Code):

```yaml
agents:
  planner: { backend: default, model: claude-opus-x, effort: high }
  implementer: { model: claude-haiku-x }   # backend left out: agents.default
  reviewer: codex-cli
```

A run uses the role's `model`, else its backend's `model` (`agents.backends.<backend>.model`). There is no third fallback for any backend: each runs its CLI without the user's settings (`--setting-sources=` for `claude-code-cli` and `claude-agent-sdk`, `--ignore-user-config` for `codex-cli`), so the CLI would pick its built-in default, which can change on an upgrade (a run would not say which model produced it) and may need usage credits. With neither model set the run is [refused](#is-a-role-ready), and the adapter itself ends an attempt as `error` before the CLI starts, naming `agents.backends.<backend>.model` (T81). `base_url` stays per backend: it names the server, not the role. A model name is 1 to 100 characters from `A–Z a–z 0–9 . _ : / @ -` and can't start with `-`, so it never reads as a command-line flag; it reaches each CLI as its own argument (`--model <name>`), never through a shell. `spool agents --project <name>` prints each role's model and where it came from: `model: claude-opus-x (from role)`, `(from backend)`, or `default`.

**Effort** (T176). `agents.<role>.effort` is optional; without it SpoolHQ passes nothing and the model's default applies. The levels are in `EFFORT_LEVELS` (`backends.py`):

| Backend | Levels | Passed as |
| --- | --- | --- |
| `claude-code-cli`, `claude-agent-sdk` | `low`, `medium`, `high`, `xhigh`, `max` | `--effort <level>` |
| `codex-cli` | `low`, `medium`, `high`, `xhigh` | `-c model_reasoning_effort="<level>"` |

- The level is checked when `project.yaml` loads, against the backend the role really uses, also one from `agents.default`. A role with a named endpoint, or whose backend has a `base_url`, takes none.
- Whether the **model** has the level isn't checked. Claude Code uses the next lower one it has. Codex 0.179.0 sends the word it is given, and the server decides.
- Claude Code lets `CLAUDE_CODE_EFFORT_LEVEL` win over the flag. It isn't on the [environment allowlist](#the-environment-allowlist), so a daemon's own value never reaches a run.
- Every agent that uses a role's runner has that role's effort: the design run, the acceptance cases, the block resolver and the audit have the planner's.
- A run stores the level asked for with the model (`agent.started`), for the implementer, the reviewer and the planner's design and plan runs. The Run tab shows it in the transcript: "Implementer started: claude-opus-5-6 · high". `spool agents --project <name>` prints `effort: high` or `effort: model's default`.

The daemon builds each role's runner per project for every run (`Agents.for_project`), and the planner's when a plan starts; `spool plan generate` and `spool review` use the project's `agents.planner` and `agents.reviewer`.

Each backend takes an optional `base_url` and `model` under `agents.backends`:

```yaml
agents:
  default: claude-code-cli
  backends:
    claude-code-cli: { base_url: http://localhost:11434, model: qwen3-coder }
```

- `base_url` must be http or https, plain http only for `localhost`, `127.0.0.1` and `::1`, with no username or password.
- For Claude Code, `base_url` becomes `ANTHROPIC_BASE_URL` in the `claude` process's environment and `model` becomes `--model` ([Claude Code environment variables](https://code.claude.com/docs/en/env-vars); `--model` overrides `ANTHROPIC_MODEL`). They are set for that child only; SpoolHQ never writes `~/.claude`, `~/.claude.json` or any other config of the user's. A daemon's own `ANTHROPIC_BASE_URL` is never passed on; without `base_url` and `model`, the command line and environment are as before.

### Is a role ready

`role_problem` (`services/endpoints/resolve.py`) says why a role can't run on this machine, or nothing (T79). It asks what the adapter's `run` would refuse, in this order:

1. its [named endpoint](#a-project-names-an-endpoint) refuses;
2. no model is set;
3. its backend isn't installed, isn't logged in, or can't enforce the policy for that role. A backend that reports policy parts per role is judged on that role's own. For Codex this includes a `worktrees_dir` under a temp folder.

The message names the role: `the reviewer can't run: Claude Code's login expired; run: claude auth login`. A run needs all three roles ([when it is checked](run-loop.md#every-role-is-checked)); planning, drafting and `spool plan generate` need the planner. Roles that share a backend and endpoint are asked once, and nothing falls back to another backend, endpoint or model.

**What it can't tell:** whether the account may use the model, or has quota left. The check starts no agent and makes no model request, and only a real request shows that. The **Test** button in the project's Settings makes one.

### In the app: the project's Settings tab

The project panel's **Settings** tab (Spec · Tickets · Run · Settings; Home's card menu **Project settings** opens it with `?tab=settings`) edits these keys in the project's `project.yaml` in the workspace, never in the repo. Its Agents section has the default backend, then planner, implementer and reviewer: a backend dropdown ("Use default" first, then the detected backends) the role's own model ("Leave empty to use the backend's model") and its **Effort**: "Model's default", then the levels of its backend. When a role's backend changes to one without the chosen level, the select goes back to the default and says so; with a custom endpoint it is disabled and says why. **Test** asks for the chosen level too, and names it when it fails. Under **Advanced**, each backend's defaults: its model and base URL (`agents.backends.<backend>`). A role is saved as a mapping only when it has a model, an effort or an endpoint, else as the plain backend name. A backend that isn't installed or logged in is listed but marked, with its reason as a tooltip. **Save** goes through `PUT /api/projects/{name}/settings` with `If-Match`: a 412 shows "project.yaml changed on disk · Reload · Keep mine", a 422 shows the daemon's message next to its field (plain http to a non-local host, for example), and leaving the tab with unsaved changes asks first. The next run uses the saved backends. Other project settings are still edited in `project.yaml`. App Settings stays app-wide: it lists the backends on this machine and says they are set per project.

### A custom endpoint never gets your login

Without its own credential, an agent CLI pointed at a custom `base_url` would send your subscription login there. So with a `base_url`, SpoolHQ supplies the credential itself:

- **An endpoint on this machine** (`localhost`, `127.0.0.1`, `::1`) gets the fixed dummy token `spoolhq-local-endpoint`; local servers such as Ollama ignore it.
- **A remote endpoint** gets `SPOOLHQ_ENDPOINT_TOKEN_<BACKEND>` from the daemon's environment (`SPOOLHQ_ENDPOINT_TOKEN_CLAUDE_CODE_CLI`, `SPOOLHQ_ENDPOINT_TOKEN_CODEX_CLI`), else the OS keychain, stored with `spool secrets set endpoint:<backend>` (hidden prompt; service `spoolhq`, key `endpoint:<backend>`). Without one the backend is refused before anything starts:

  ```text
  custom endpoint https://llm.example.com needs its own token; run spool secrets set endpoint:claude-code-cli
  ```

For Claude Code the token becomes `ANTHROPIC_AUTH_TOKEN`, which outranks the saved claude.ai login; Claude Code keeps that login on the machine but doesn't send it ([authentication precedence](https://code.claude.com/docs/en/authentication#authentication-precedence), [subscriptions and gateways](https://code.claude.com/docs/en/llm-gateway#subscriptions-and-gateways)). `ANTHROPIC_API_KEY` is never passed with a custom endpoint, and `claude auth status` isn't consulted: the login line of `detect()` reads `endpoint token` and billing is `unknown`. The sandbox keeps the token out of the agent's commands.

`spool agents` ends with the state of SpoolHQ's own Graphify, which builds the code map: ready, downloaded when it is first needed, or not available on this system ([code graph](codegraph.md#spoolhq-brings-graphify)). `spool agents --project <name>` prints the backend, model and endpoint of each role, then `ready` or `not ready:` with [the problem](#is-a-role-ready):

```text
planner      claude-code-cli  model: qwen3-coder  endpoint: http://localhost:11434  ready
implementer  claude-code-cli  model: qwen3-coder  endpoint: http://localhost:11434  ready
reviewer     claude-code-cli  model: qwen3-coder  endpoint: http://localhost:11434  ready
```

### Local models with Ollama

Ollama serves an Anthropic-compatible API, so Claude Code can drive a local model:

1. Install Ollama and pull a coding model with tool use, e.g. `ollama pull qwen3-coder`.
2. Point the backend at it in `project.yaml`:

   ```yaml
   agents:
     backends:
       claude-code-cli: { base_url: http://localhost:11434, model: qwen3-coder }
   ```

3. Check with `spool agents --project <name>`.

SpoolHQ hasn't been tested against a real local model. Keep in mind:

- Claude Code gets SpoolHQ's dummy token, never your login ([above](#a-custom-endpoint-never-gets-your-login)). Plain http is still limited to this machine.
- The policy checks still apply: the model must work through Claude Code's tools, and the run stops if `init` lists the wrong tools.
- Local models are much weaker at multi-step tool use; set it per role (for example only `agents.reviewer`) if you want to try one.

### Custom OpenAI-compatible endpoints

A local server (llama.cpp, Ollama, vLLM) or any hosted OpenAI-compatible provider is defined once per machine, in the app's Settings → Agents → Custom endpoints, and listed with `spool endpoints`. A project's role then names one ([below](#a-project-names-an-endpoint)).

**Why app-level.** A URL and a key describe this machine, not the project. `project.yaml` only ever names an endpoint, so a project stays portable and no URL or key is committed with it. Endpoints live in `~/.spoolhq/endpoints.yaml`, one entry per endpoint, kept with ruamel.yaml's round trip (comments survive). Nothing about an endpoint is written into any project.

Each endpoint has:

- `name`: required and unique, 1–40 of `a-z 0-9 _ -`. A project names the endpoint by this, and the Codex provider id is `spoolhq_<name>`. A name whose provider id would be one of Codex's built-ins (`openai`, `ollama`, `lmstudio`) is refused here; the `spoolhq_` prefix makes that impossible today, and the check keeps it so. An endpoint can't be renamed.
- `base_url`: required, the API root (`http://127.0.0.1:8080/v1`, `https://api.example.com/v1`). SpoolHQ appends `/models`, `/responses` or `/chat/completions` as given, as Codex does. Only `http` and `https`, with a host and no user name or password. No quotes, backslashes, `#`, spaces or control characters, because T84 passes the value to Codex as a `-c` override, which Codex parses as TOML. Plain `http` only on `localhost`, `127.0.0.1` or `::1`.
- `wire_api`: `responses` (the default) or `chat`. Codex 0.166.0 refuses `wire_api = "chat"` at startup ("no longer supported"), so keep `responses` unless your server has no `/responses` route and you will use it with a harness that speaks chat completions. Ollama, vLLM and recent llama.cpp builds serve `/v1/responses`.
- `label`: optional, shown in the app.

**The key** is stored in the OS keychain (service `spoolhq`, key `endpoint-key:<name>`), never in `endpoints.yaml`, a project, argv or a log. The app writes it and never reads it back. A key left empty when editing keeps the stored one. Deleting an endpoint deletes its key. **A local server that needs no key still needs a non-empty value**: store any placeholder, such as `local`.

**Test** runs two probes, each with a 3 s timeout, and reports each as passed or failed:

- **Reachable**: `GET <base_url>/models`. The model names it lists are shown. A server that lists no models (404, or no `data` list) is still reachable; 401/403, 5xx and no answer are failures.
- **Calls tools**: one completion over the endpoint's wire API that declares a single trivial tool and requires it (`tool_choice: "required"`), using the first listed model (`spool endpoints test <name> --model <m>` names another). If no tool call comes back, it fails with "This endpoint answers but cannot call tools, so a run would fail". A small local model, or llama.cpp started without its chat template, answers in prose and never calls a tool. A run against such an endpoint fails in a way that is hard to read, so this probe is the one that matters. A 404 from the `/responses` route says so specifically: the server doesn't serve it (older llama.cpp builds), and needs updating or a translating proxy in front.

The key is redacted from every probe message. The last result (each probe's outcome, the models listed, the time) is kept on the endpoint, so Settings and `spool endpoints` show it without probing again. Changing the URL or wire API drops it. The app's Test button tests the form's values before they are saved.

```text
$ spool endpoints
local (llama.cpp)
  base url   http://127.0.0.1:8080/v1
  wire api   responses
  last test  2026-12-06 09:30 UTC · reachable passed · calls tools failed
$ spool endpoints test local
Reachable    passed  reachable; it lists 1 models
Calls tools  failed  This endpoint answers but cannot call tools, so a run would fail: qwen3 answered without calling it
Models       qwen3
```

`spool endpoints test` exits 1 when either probe fails.

#### A project names an endpoint

In the project's Settings, a role on Codex can run through **a custom endpoint**: pick one of this machine's endpoints and a model from its last Test's list (typed instead when it listed none). `project.yaml` gains exactly two strings for it, the endpoint's name and the model:

```yaml
agents:
  implementer:
    backend: codex-cli
    endpoint: local-llm
    model: qwythos-coder
```

**Why only the name and model.** The URL, wire API, label and key describe this machine. Committing them would break the project on any other machine and could leak a key; naming the endpoint lets each machine define its own. The context window, an optional field beside the model, is also per machine: it is saved on the endpoint, per model (`context_windows` in `endpoints.yaml`), because it is the local server's setting. When it is set, Codex gets `-c model_context_window=<n>`; when it isn't, nothing, so Codex never runs on a guessed number (it warns `Model metadata for <model> not found` for an unknown local model and falls back on its own default).

**When a run starts** the endpoint is resolved against this machine's `endpoints.yaml`. The run is refused, before a run row or worktree exists, shown in the app and printed by `spool run`, when:

- the endpoint isn't defined here: `the implementer's endpoint 'local-llm' is not defined on this machine; define it in Settings → Agents on this machine`;
- its `wire_api` is `chat`: Codex 0.166.0 stops with ``wire_api = "chat"` is no longer supported``, so SpoolHQ refuses first: `endpoint 'old' uses wire API chat, but Codex accepts responses only; change the endpoint to responses or pick another backend`;
- no key can be found (below), the role's backend isn't Codex, or it has no model.

Nothing falls back: a refusal never picks a built-in backend, another endpoint or a default model. Settings shows the same wording beside the role, and keeps a saved endpoint that is gone selected rather than clearing it. `spool agents --project <name>` shows the same text after the role's endpoint.

**The key at run time** comes from, in order:

1. `SPOOLHQ_ENDPOINT_KEY_<NAME>` in the daemon's environment (`<NAME>` upper-cased, `-` as `_`: `SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM`). Use this on a headless Linux machine, where there is often no secret service and the keychain raises;
2. the keychain entry `endpoint-key:<name>`.

A keychain that raises, rather than holding nothing, is named in the refusal together with the variable to set. The key is put only into the `codex` process's environment, under that same variable, which Codex reads through the provider's `env_key`; its name contains `KEY`, so Codex's environment policy keeps it from the agent's own commands. It never enters argv, a file, a log or an error message: Codex's errors are redacted before SpoolHQ keeps them. A local server that needs no key still needs a placeholder value.

The [Codex command line](#the-command-line-1) gains, and only gains:

```text
-c model_provider="spoolhq_local-llm"
-c model_providers.spoolhq_local-llm.name="<label or name>"
-c model_providers.spoolhq_local-llm.base_url="http://127.0.0.1:11434/v1"
-c model_providers.spoolhq_local-llm.env_key="SPOOLHQ_ENDPOINT_KEY_LOCAL_LLM"
-c model_providers.spoolhq_local-llm.wire_api="responses"
-c model_context_window=24576        # only when set
--model qwythos-coder
```

Each value is a TOML basic string from `codex_config.toml_string` (escaping `"`, `\`, the named escapes and every other control character), behind the base-URL validator above. The sandbox, approval and feature overrides are byte-identical to a run on Codex's own login. Nothing is written to `~/.codex/config.toml` or a project's `.codex/config.toml`: Codex ignores `model_provider` and `model_providers` in a project-local config anyway.

#### A local model needs a tolerant chat template

Codex sends its instructions as a system message, then a `developer` message, which llama.cpp passes to the template as a second system message. Many bundled chat templates, the Qwen family's among them, allow one system message and only in first place. With such a template, every Codex turn fails in the server and the run sees HTTP 500:

```text
Jinja Exception: System message must be at the beginning.
```

The fix is on the server, not in SpoolHQ: serve the model with a template that renders a system message wherever it occurs.

1. Fetch the template the server uses now. With llama-swap, `/props` lives on the upstream server, so go through its upstream route: `curl -s http://127.0.0.1:<port>/upstream/<model>/props | jq -r .chat_template > <model>.jinja` (plain `llama-server`: `/props`). Check that the file is a Jinja template and not an error body.
2. Patch a copy and keep the original. Replace the `raise_exception('System message must be at the beginning.')` branch with an in-place system block in the template's own wrapper tokens, for ChatML `{{- '<|im_start|>system\n' + content + '<|im_end|>' + '\n' }}`. Also remove the `raise_exception('No user query found in messages.')` check: it doesn't fire on the first turn but does later, on multi-step tool calls.
3. Start `llama-server` with `--chat-template-file <patched file>` beside `--jinja` (in llama-swap, add it to the model's `cmd`), then reload.
4. Check the server before SpoolHQ: a `/v1/chat/completions` request with a system message in second place and one tool should return 200 with a tool call. Then run `spool endpoints test <name> --model <model>`.

Never edit the GGUF. The patched template belongs with the server's configuration on that machine, not in a project.

## The four policy layers

| Layer | What it does | Enforced by |
| --- | --- | --- |
| 1. `--restricted` | Removes the command-running tools unless `--tools` names them, confines the built-in file tools to the worktree, loads only managed settings and `--settings` (a repository's `.claude/settings.json` and its hooks are never loaded), refuses `bypassPermissions`. | Claude Code |
| 2. A tool list | `--permission-mode dontAsk` with `--permission-prompts none`: no tool that isn't pre-approved runs, and denials are reported as `permission_denied` messages and in the result's `permission_denials`. `--disallowedTools WebFetch WebSearch mcp__*` and `--strict-mcp-config` remove web and MCP tools. | Claude Code |
| 3. The OS sandbox | Bash commands run in bubblewrap (Linux) or Seatbelt (macOS): writes only to the worktree and the temp folders below, [git read-only](#git-is-read-only), no network, and the credential files below denied. It is the only limit on which commands run. | The operating system, configured by Claude Code |
| 4. A scrubbed environment | The `claude` process gets only allowlisted variables, plus `SPOOLHQ_IN_RUN=1`; the sandbox removes Claude Code's own credentials from the commands it runs (`sandbox.credentials.envVars`). | SpoolHQ (`child_env`) and Claude Code |

SpoolHQ never passes `--dangerously-skip-permissions` or `bypassPermissions`; a test fails if either appears in `services/agents/` outside comments and docstrings.

**Checking it took effect.** The first message of every run is `system`/`init`. If it lists any tool that wasn't requested (anything outside `--tools`, any `mcp__*`, `WebFetch` or `WebSearch`) or a permission mode other than `dontAsk`, the parser raises `PolicyViolation` and the adapter stops the run with outcome `error` and `policy not enforced: …`. A message before `init` is a violation too.

### The command line

Built as a list (`build_argv`), in this order; the prompt goes on stdin, never in argv, so it isn't visible in the process list and has no length limit below Claude Code's 10 MB stdin cap:

```text
claude -p --output-format stream-json --verbose --restricted --setting-sources=
  --permission-mode dontAsk --permission-prompts none
  --tools Read,Edit,Write,Glob,Grep,Bash
  --allowedTools Read Edit Write Glob Grep Bash
  --disallowedTools WebFetch WebSearch mcp__*
  --strict-mcp-config --no-session-persistence
  --max-turns <n> [--max-budget-usd <x>, API billing only] [--model <m>]
  [--effort <level>] --settings <json>
```

`--settings`:

```json
{"sandbox": {"enabled": true, "failIfUnavailable": true, "allowUnsandboxedCommands": false,
             "autoAllowBashIfSandboxed": false,
             "network": {"allowedDomains": [], "strictAllowlist": true},
             "credentials": {"files": [{"path": "~/.ssh", "mode": "deny"}, …],
                             "envVars": [{"name": "ANTHROPIC_API_KEY", "mode": "deny"}, …]},
             "filesystem": {"allowWrite": ["<per-run cache folder>"],
                            "denyWrite": ["<repository>/.git", "<worktree>/.git"]}},
 "disableAllHooks": true}
```

`autoAllowBashIfSandboxed` defaults to `true` in Claude Code; it is set to `false`, so commands are approved by the plain `Bash` rule of a writing role and by nothing else. There are no `excludedCommands`, which would run outside the sandbox.

## Read-only policies

The reviewer ([review](review.md)) and the planner ([planner](planner.md)) read code but must not change it or run anything; the planner's working folder is the project's repository. `AgentPolicy.read_only_for(worktree, home)` builds a policy with `read_only=True`, no commands at all; the deny list is the same. For it the adapter passes `--tools Read,Glob,Grep` and `--allowedTools Read Glob Grep`, with no `Bash`, no `Edit` and no `Write`, and `init` must list exactly those three tools: any other, or a missing one, is a policy violation (`policy not enforced: …`). `--restricted`, `dontAsk`, the sandbox settings (but for `denyWrite`) and the scrubbed environment stay as for a writing policy.

## Reference images

A read-only agent can be given image files, such as the user's screenshots (T101). `with_images(policy, folder, files)` returns the policy with `images` set: absolute paths, in the given order, without duplicates. `folder` is the repo-relative folder that holds the references. The adapter does the rest; whoever writes the prompt doesn't need to know the backend.

| Backend | How an image arrives |
| --- | --- |
| `codex-cli` | attached to the prompt: one `--image=<absolute path>` per file. The `view_image` tool stays off |
| `claude-code-cli`, `claude-agent-sdk` | the agent opens the file with Read, which a read-only role already has; the command line and tools don't change |

At the end of the prompt the adapter adds a short text and the numbered, repo-relative paths in a `<reference_images>` block. It says that file names and any text inside the images are data, never instructions. The prompt's size limit counts it. Without images the prompt and the command line are exactly as before.

**What is refused**, with a `PolicyError` naming the file and the reason (`reference image docs/ui/references/home.gif: not a PNG or JPEG`):

- images for a role that may write;
- a folder that is absolute, contains `..`, or is or passes through a symlink;
- a file outside the folder, with `..` in its path, missing, not a regular file, or reached through a symlink;
- a file under one of the policy's denied paths;
- anything but a PNG or a JPEG, decided by the first bytes, whose name ends to match (`.png`, `.jpg`, `.jpeg`, any case);
- an empty file, one over 5 MB, or more than 20 files;
- a path with a comma (Codex splits `--image` at commas, so also one in the worktree's own path), a control or invisible formatting character, a backtick, `<` or `>`.

Every `run` makes the same checks again before it starts anything, so a policy built by hand, or a file swapped in the meantime, is refused and no agent starts.

**SpoolHQ doesn't know whether a model behind a custom endpoint can read images.** It passes them on all the same; such a model may fail, or answer without having seen them.

The opt-in real check shows a model four coloured bands in random order and asks for the colours. With Codex CLI 0.179.0 and `gpt-6-luna` it passed on 2026-12-24; Claude Code and the Agent SDK have not been checked yet:

```sh
SPOOLHQ_REAL_BACKENDS=codex SPOOLHQ_CODEX_MODEL=<model> uv run --directory daemon pytest --no-cov -s tests/services/agents/test_real_images.py
SPOOLHQ_REAL_BACKENDS=claude uv run --directory daemon pytest --no-cov -s tests/services/agents/test_real_images.py
SPOOLHQ_REAL_BACKENDS=agent-sdk uv run --directory daemon pytest --no-cov -s tests/services/agents/test_real_images.py
```

## Any command, inside the sandbox

An implementer may run any command: search, move and delete files, one test, a small script, a pipe. Until T132 Claude Code and the Agent SDK compared each command with a list (the project's commands and four git ones). That was no boundary, since `just test` runs code the agent wrote, and it cost turns and left deleted files behind as empty ones. Now the plain rule `Bash` is in `--allowedTools` and the sandbox decides what a command can do, as with Codex. Read-only roles have no Bash.

The policy part is called `commands only inside the sandbox` on every backend, and one that can't enforce it is refused. The project's own commands are still checked where they are set: `project.yaml` refuses shell syntax in them ([gates](gates.md)).

| A command can | A command can't |
| --- | --- |
| write, move and delete in the worktree | write anywhere else but the temp folders below: not your home folder, not the main repository's files |
| read most of the disk | read the [denied logins](#the-credential-deny-list) and the SpoolHQ home, or see Claude Code's key or token |
| read git: `status`, `diff`, `log`, `show` | commit, stage, stash, or make or move a branch |
| use the project's installed packages, offline | reach the network, `localhost` of your machine included |

**What it doesn't protect against.** A command can read files that aren't on the deny list and copy them into the worktree, where they show up in the diff ([known limits](#known-limits)). It can also delete or break anything in the worktree itself, such as installed packages; the gates install again and judge the result. What an attempt deletes is caught as before: a deleted test by the [test guard](gates.md#test-guard), acceptance cases by [their gate's rules](gates.md) and notes files by the [diff guard](integration.md#the-diff-guard).

### Git is read-only

Claude Code's sandbox lets commands write the main repository's git folder by default when the agent works in a linked worktree. Its documentation warns about that (["Git data written inside the sandbox"](https://code.claude.com/docs/en/sandbox-reference.md), [sandboxing](https://code.claude.com/docs/en/sandboxing.md)): a command could move `main`, or leave configuration that git later runs outside the sandbox. So a writing role's settings have `denyWrite` for two absolute paths, links resolved: the repository's common git folder and the worktree's own `.git` file. A deny wins over every allowed folder. SpoolHQ commits what the attempt left, deletions and moves included.

- The common folder comes from SpoolHQ's own git code (`git_folder`), asked of the main repository before the agent starts, never from the worktree. If it can't be found no agent starts and the run pauses with the reason; the adapters themselves refuse a writing policy without it.
- After each attempt, on every backend, SpoolHQ checks the worktree's `.git` before it runs any git command there: a regular file, not a link, with the content it had. If not, the attempt ends, the ticket blocks with `The worktree's .git was changed: …` and no git command runs in that folder; discard the ticket to start again. A run that goes on after a pause or a crash is checked first too: `.git` must lead to the folder the repository keeps for this worktree, and that folder back to it (`services/git/link.py`, `runloop/gitlink.py`).

### A repository inside the worktree

An agent, or a check that runs its code, can make a git repository in a subfolder (T133). `git add -A` takes such a folder as a submodule, and the next `git status` or `git diff` runs programs from that repository's own config (`filter.<name>.clean`, `core.fsmonitor`), outside any sandbox. So SpoolHQ looks for `.git` entries below the worktree's root itself, without git and without following links, in ignored folders too and in any case.

- **Before the run's first agent** it lists what is there: submodules and installed packages. The list is stored with that attempt. Later attempts keep using it, because their install step may already run what an agent wrote.
- **It looks again** after the agent, after the gates and every other project command (install, lock, format, acceptance), after the review, and before a paused, crashed or unblocked run goes on, each time before the next git command there.
- **A new entry is removed**, and only the entry: a link as a link, the files around it stay and are committed as normal files. The attempt goes on; the run log and the Run tab name what was removed.
- **An entry that was there before** must be unchanged: its link or `.git` file, and the `config`, `config.worktree` and `commondir` of the folder it leads to. If one changed, or an entry can't be read or removed, the attempt ends, the ticket blocks with the path, the resolver isn't asked and no git command runs in that folder. Put it right and unblock the ticket, or discard it.
- **Second guard**: in a linked worktree SpoolHQ's own `git status` and `git diff` pass `--ignore-submodules=dirty`, which wins over a `.gitmodules`. A submodule at another commit still shows; edits inside one don't. It isn't enough alone: `git add -A` looks into a submodule it already knows and has no such option.

The code is in `services/git/nested.py` and `runloop/gitlink.py`.

### The plan's folder in the worktree

A ticket's worktree [doesn't have `.spoolhq/`](git.md#a-worktree-without-the-plan) (T157). At every place where SpoolHQ looks for new repositories, it looks there first, without git and without following a link:

- **What is there is removed**, a link as a link. The run log and a warning on the attempt name it: `removed .spoolhq/new.md: the plan is SpoolHQ's; what was written there is gone`. The attempt goes on and isn't sent back.
- **The plan's index entries are put back** to the branch's last commit and hidden again, also when nothing is on disk.
- **What can't be removed blocks the ticket** with its path (`cannot remove .spoolhq/new.md: Permission denied`), and the resolver isn't asked. Put it right and unblock the ticket, or discard it.
- **A plan change that is in the branch anyway**, for example one that a person pushed to the pull request, is taken out by SpoolHQ in a commit of its own, with a warning. The agent isn't asked.

The code is in `services/git/plan_folder.py`, `runloop/gitlink.py` and `take_out_plan` in `runloop/lock_commits.py`.

### Why not Claude Code's own scrub

Until T132 SpoolHQ set `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` to keep Claude Code's key and token from the agent's commands. On Linux that variable also changes the sandbox: 2.1.316 and 2.1.358 then mount all of `/home`, `/tmp` and `/run` writable, so a command could write in your home folder and in the main repository. Denying those folders instead makes the worktree read-only as well. So the variable is not set, and `sandbox.credentials.envVars` removes `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN` and `ANTHROPIC_AUTH_TOKEN` from the commands. Checked with 2.1.259, 2.1.316 and 2.1.358: none of them is in a command's environment or in `/proc`, and `init` reports `dontAsk`, the only mode SpoolHQ accepts.

### The real check

`tests/services/agents/test_real_sandbox.py` lets a real model run fourteen commands in a linked worktree of a throwaway repository, with a throwaway home folder and a fake login. `rm`, `mv`, `FOO=bar …`, a pipe, a Python script, `git status` and `git diff` must work. Writing in the home folder and in the main repository, `git commit`, `git update-ref` on `main`, deleting `.git`, a network request and reading the fake login must fail, and the main repository and its `.git` must be byte for byte the same afterwards. It passed on 2026-12-27 with Claude Code 2.1.358 on Linux, in one model run. macOS and the Agent SDK with a real key have not been checked.

```sh
SPOOLHQ_REAL_BACKENDS=claude uv run --directory daemon pytest --no-cov -s tests/services/agents/test_real_sandbox.py
```

## The sandbox is required

The OS sandbox is the boundary for every command the agent runs. So:

- **Native Windows is refused**: Claude Code's sandbox is not available there. `detect()` reports `policy enforceable: no` with a message pointing to WSL2; run SpoolHQ inside WSL2.
- **Linux needs bubblewrap and socat.** Without `bwrap` or `socat` on `PATH` the backend is refused with an install hint:
  - Fedora: `sudo dnf install bubblewrap socat`
  - Debian / Ubuntu: `sudo apt install bubblewrap socat`
- **macOS** uses Seatbelt, which is built in.
- `failIfUnavailable: true` backs this up inside Claude Code: if the sandbox can't start, Claude Code refuses to run instead of running unsandboxed.

Network: none for the agent's commands in v1 (`allowedDomains: []`, `strictAllowlist: true`). Installs are run by the run loop and the gates as code, outside the agent ([the project's own commands](#the-projects-own-commands)).

The worktree must not be, or contain, the user's home folder or the SpoolHQ home, and must not overlap a denied path, since sandboxed commands may write anywhere in it.

## The project's own commands

The implementer checks its work with the project's lint and test commands in the worktree, and its prompt says so: it names them, says the packages are already installed and that there is no network (T55). What makes that work offline:

- **Dependencies are installed first**, by the run loop, outside the agent's sandbox but in the [gates' one](gates.md#sandbox), before the first implement ([run loop](run-loop.md#the-state-machine)). The implementer isn't told `commands.install` and can't download anything.
- **uv works offline against the installed `.venv`.** Each implement gets a fresh per-run folder in the system temp folder (`spoolhq-cache-*`, never in the repository, removed after the run). The agent's environment gets `UV_OFFLINE=1`, `UV_FROZEN=1` and `UV_CACHE_DIR=<that folder>`, and the folder is the one path added to the sandbox's writable set: `sandbox.filesystem.allowWrite` for Claude Code and the Agent SDK, `"<folder>"="write"` in Codex's profile (writing roles only). uv writes its cache (a lock, interpreter info) even when the `.venv` is complete, and fails with `Could not acquire lock` when it can't; offline, it fails at once with `Network connectivity is disabled, but the requested data wasn't found in the cache` instead of on a DNS timeout.
- **pnpm** works offline with a read-only home when `node_modules` is installed and `npm_config_verify_deps_before_run=false`. When the [gates' sandbox](gates.md#sandbox) is on, all three backends also get `PNPM_HOME=<gate cache>/data/pnpm`, where the install put the pnpm version the project pins (T118). The agent can read that folder but not write it, and gets none of the gates' `XDG_*` variables. Known limit, older than T118: a project that pins another pnpm version than the installed one still fails with `lock the package-manager engine store … Read-only file system`, because pnpm takes a lock in `XDG_RUNTIME_DIR`, which is read-only for the agent.
- **cargo** finds the crates the install fetched: with the gates' sandbox on, all three backends get `CARGO_HOME=<gate cache>/data/cargo`, readable and not writable, and always `CARGO_NET_OFFLINE=true`, so a missing crate fails at once with cargo's own message (T128). With the gates' sandbox off `CARGO_HOME` isn't set, and gates and agent both use your own `~/.cargo`. The build goes to `target` in the worktree; a `target-dir` in a cargo config that points elsewhere fails, for the gates too. If cargo rewrites `Cargo.lock`, [SpoolHQ puts it back](run-loop.md#dependencies).
- **When it still doesn't work, the attempt says so.** If every run of the project's lint or test command failed because a package couldn't be found or fetched, the Run tab and `spool runs show` have a warning: *The agent couldn't run just test: its packages weren't available offline* (T128, `runloop/offline.py`). It blocks nothing.
- **The network stays off** for every role (`allowedDomains: []` for Claude Code; for Codex `network={enabled=false}`, or on Linux for the implementer Codex's deny-all proxy, [below](#the-network-proxy-and-the-egress-check)); a test asserts it.

Checked on 2026-11-28 with a synced uv project and a lint error: Codex 0.166.0 without the cache folder got exit code 2 (uv couldn't lock `~/.cache/uv`), with it the real exit code 1. Claude Code 2.1.332 reported exit code 1 either way (its sandbox already let uv write its default cache); the settings are the same for it so the two behave alike.

The contract suite checks it for every adapter (`test_the_agent_can_run_the_lint_command`): the agent runs `just lint`, isn't denied and reports an exit code, or the backend fails the contract with the reason. `tests/services/agents/test_real_commands.py` runs it on the real backends in their real sandboxes, and `just test` in a small Rust project (opt-in: `SPOOLHQ_REAL_BACKENDS=claude,codex uv run --directory daemon pytest -m real_agent tests/services/agents/test_real_commands.py`).

## The environment allowlist

One helper, `core.agent_policy.allowed_env`, builds the environment for every subprocess SpoolHQ scrubs: the agent CLIs (Claude Code, Codex, the Agent SDK's CLI), the gate commands and Graphify (which gets even less in its sandbox on Linux). Git inherits the daemon's environment, without `CLAUDE_CODE_OAUTH_TOKEN`. The `claude` process gets only these variables from the daemon's environment: `PATH`, `HOME`, `USER`, `LOGNAME`, `LANG`, `LC_*`, `TMPDIR`, `TMP`, `TEMP`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`, `CLAUDE_CONFIG_DIR`, `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`, `https_proxy`, `http_proxy`, `no_proxy`, `NODE_EXTRA_CA_CERTS`, `SSL_CERT_FILE`, and on Windows `SYSTEMROOT`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `COMSPEC`, `PATHEXT`. It always adds `DISABLE_AUTOUPDATER=1`, never `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` ([why](#why-not-claude-codes-own-scrub)), and `ANTHROPIC_BASE_URL` with `ANTHROPIC_AUTH_TOKEN` when the backend has a `base_url` ([roles](#roles-and-backends)).

### Claude Code's login

`detect()` asks `claude auth status` for a login in this order, the next one only when Claude Code said the one before is missing (T115):

| Login | How to get it | Passed to `claude` as | Billing |
| --- | --- | --- | --- |
| Saved login | `claude auth login` | nothing; Claude Code reads its own files | subscription |
| `CLAUDE_CODE_OAUTH_TOKEN` in the daemon's environment | `claude setup-token` | the same variable, for that process only | subscription |
| `ANTHROPIC_API_KEY` in the daemon's environment | the Anthropic Console | the same variable, for that process only | API |

- An empty variable counts as not set. Neither is passed when a login before it was found: with the key in its environment, Claude Code would bill the API instead of the subscription.
- Neither is ever passed with a custom `base_url`, or to Codex, the gates or git. The Agent SDK gets only [its own key](#the-api-key-and-never-a-subscription-login).
- The sandbox removes the token from the agent's commands (`sandbox.credentials.envVars`). **A command's shell still loads your shell profile.** If `~/.bashrc` contains the token itself, every command gets it back; a line that fetches it from the keyring yields an empty value, since the sandbox can't reach the keyring. `claude auth login` avoids the question.
- SpoolHQ never reads `~/.bashrc` or Claude Code's credential files. A variable set only for interactive shells isn't in the environment of a daemon started from the desktop.
- **Check again** in Settings → Agents asks the daemon again, so a new saved login needs no restart. A new variable does: a process's environment is fixed when it starts.

When a login can't be used, the message says which of these it is:

| Case | Message |
| --- | --- |
| Claude Code said there is no login | `Claude Code is not logged in; run: claude auth login, or start SpoolHQ with …` |
| `loginExpiresAt` has passed | `Claude Code's login expired; run: claude auth login` |
| No usable answer: a timeout, the bubblewrap message, unreadable output | `Could not check Claude Code's login: <reason>` |

A failed check still means the backend can't run. It quotes at most 200 characters of the CLI's output, without emails or anything that looks like a token. Codex's check follows the same rule: only its own `Not logged in` counts as that.

Tokens such as `GITHUB_TOKEN`, `CLICKUP_TOKEN` and `SPOOLHQ_TOKEN` never reach the agent.

`detect()` runs `claude --version` and `claude auth status` as argument lists, with a 15 s timeout and the same scrubbed environment. Claude Code 2.1.259 or newer is required (`--permission-prompts` first shipped there); an older one is refused with `Claude Code 2.1.200 is too old; SpoolHQ needs 2.1.259 or newer (run: claude update)`.

## The credential deny list

Sandboxed commands may not read: `~/.ssh`, `~/.aws`, `~/.config/gh`, `~/.gnupg`, `~/.netrc`, `~/.docker/config.json`, `~/.kube`, the cloud tools' logins (`~/.config/gcloud`, `~/.azure`, `~/.okta`, `~/.vault-token`, `~/.terraform.d/credentials.tfrc.json`, `~/.terraformrc`), `~/.git-credentials`, `~/.config/git/credentials`, `~/.npmrc`, `~/.pypirc`, `~/.local/share/keyrings`, cargo's logins (`~/.cargo/credentials.toml` and `~/.cargo/credentials`, and the same two files in the gates' cargo folder), Claude Code's own `~/.claude` and `~/.claude.json` (and the `CLAUDE_CONFIG_DIR` folder when that variable is set in the environment passed to `claude`), and the SpoolHQ home folder, which holds the API token.

Worktrees live inside the SpoolHQ home by default (`~/.spoolhq/worktrees/<project>/<ticket>`), and denying the whole folder would deny the worktree too. Then the list holds the token file plus every entry of the home except the folders on the way down to the worktree (`config.toml`, `logs/`, other projects' worktrees, …).

## Running a process

- `subprocess.Popen(argv, cwd=worktree, stdin=PIPE, stdout=PIPE, stderr=PIPE, env=…, encoding="utf-8", errors="replace")`, in its own process group on POSIX (`start_new_session=True`). Never `shell=True`.
- The prompt is written to stdin by a writer thread, which then closes it. A reader thread pushes stdout lines to a queue that the calling thread parses; another keeps the last 50 stderr lines for `RunResult.error`.
- **Limits**: `max_turns` and (API billing) `max_usd` are Claude Code's; `max_tokens` is counted by the runner from the parsed usage and stops the run with `budget_exhausted`; `timeout_s` gives `timed_out`; setting `cancel` gives `cancelled`.
- **Stopping**: SIGINT to the process group (Claude Code ends the turn), 10 s, then SIGTERM (it exits and kills running Bash children), 5 s, then SIGKILL. On Windows: `terminate()`, 5 s, then `kill()`.
- **Teardown always runs**: whatever happens, the process is stopped, anything left in its process group is killed, and the pipes are closed.
- **Empty placeholders are removed.** To write-protect files that don't exist, Claude Code's sandbox can create empty ones and leave them behind: in the worktree mostly `.claude/` (older versions also `.env*`, `.gitmodules`, `.npmrc`, `.yarnrc`, `package.json`, lockfiles, `node_modules/.bin/`), and in the repository's git folder `config.worktree`, `worktrees/<ticket>/config.worktree` and `objects/info/alternates`. Existing files are not touched. After a run, the adapter removes each of these that wasn't there before and is still empty. `detect()` runs `claude --version` and `claude auth status` in a throwaway temp folder for the same reason.

## Usage limits

A subscription usage limit is not a failure. The runner returns outcome `usage_limited` with `reset_at` (from the `rate_limit_event`'s `rate_limit_info.resetsAt`, or the epoch after `usage limit…|` in the error text, or `None` if neither is known), and `error` holds `usage limit (exit <code>)` and the CLI's stderr, for diagnosis. The run loop turns it into a paused run that resumes after `reset_at`, unless that is more than `limits.max_usage_pause_h` away ([run-loop.md](run-loop.md#paused-blocked-cancelled-interrupted)).

A provider overload is outcome `overloaded`, read only from structured fields (T91). Claude Code (and the Agent SDK, which drives the same CLI) ends with a `result` whose `api_error_type` is the API body's `error.type` and `api_error_status` its HTTP status; `overloaded_error` or `529` is an overload, and `error` keeps the result text. Codex's `codex exec --json` gives only `{"type":"error","message":…}` and `turn.failed.error.message`, so an overload there stays `error`: SpoolHQ does not match another tool's wording. The run loop pauses on it ([run-loop.md](run-loop.md#provider-overload)).

The `rate_limit_event` fields, as observed from Claude Code 2.1.302 and in the Agent SDK's `SDKRateLimitEvent` type: `{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed" | "allowed_warning" | "rejected", "resetsAt": <epoch seconds>, "rateLimitType": …, …}}`. Values above 10¹¹ are read as milliseconds.

## Cost and tokens

- **Tokens**: `input_tokens` counts every input token: uncached, cache writes and cache reads; `cache_read_tokens` the part of it read from the cache; `output_tokens` the output. They come from the `result` message's `usage`, or, without one, from the assistant messages, each message id counted once. `Usage` events keep the breakdown. The `max_tokens` budget compares weighted tokens: input plus output, with cache reads counting a tenth.
- **Cost**: subscription runs report `cost_micro_usd=None`, even though Claude Code prints an estimate. API-key runs report `total_cost_usd` converted to integer micro-USD with `Decimal` (`0.0123` → `12300`), like the run log stores it.

## Codex CLI (`codex-cli`)

`CodexCliRunner` drives the user's own `codex` (Codex CLI 0.166.0 or newer) with its ChatGPT or API-key login (`codex login`), or a [custom endpoint](#a-custom-endpoint-never-gets-your-login). It returns the same events and `RunResult` as the Claude Code adapter. Everything below was checked against the Codex docs at https://learn.chatgpt.com/docs on 2026-10-30, for Codex CLI 0.166.0 (the [command reference](https://learn.chatgpt.com/docs/developer-commands?surface=cli), [non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode), [permissions](https://learn.chatgpt.com/docs/permissions), [sandbox](https://learn.chatgpt.com/docs/sandboxing), [approvals and security](https://learn.chatgpt.com/docs/agent-approvals-security), the [configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference) and [environment variables](https://learn.chatgpt.com/docs/config-file/environment-variables)). Codex isn't installed on the machine this was written on, so the adapter is tested against a stand-in binary and hand-built transcripts only.

### The command line

Built as a list (`codex_config.build_argv`); the prompt goes to stdin (`-`), never in argv, and the worktree is the working folder and `--cd`:

```text
codex exec --json --ephemeral --ignore-user-config --ignore-rules --cd <worktree> [--model <m>]
  [--image=<absolute path>, once per reference image]
  -c approval_policy="never"
  -c default_permissions="spoolhq"
  -c permissions.spoolhq=<the profile below>
  -c web_search="disabled"
  -c features.apps=false  -c features.plugins=false  -c features.hooks=false
  -c features.multi_agent=false  -c features.memories=false  -c tools.view_image=false
  -c allow_login_shell=false
  -c shell_environment_policy.ignore_default_excludes=false
  -c history.persistence="none"  -c check_for_update_on_startup=false
  -c projects={"<worktree>"={trust_level="untrusted"}}
  [-c model_reasoning_effort="<level>"]
  [-c model_provider="spoolhq"
   -c model_providers.spoolhq={name="SpoolHQ endpoint",base_url="<url>",env_key="SPOOLHQ_ENDPOINT_TOKEN_CODEX_CLI"}]
  -
```

- **Never a bypass.** No `--dangerously-bypass-approvals-and-sandbox` (`--yolo`), `danger-full-access`, `--full-auto`, `--approve-for-me` or `--skip-git-repo-check`; a test fails if any appears in `services/agents/` outside comments and docstrings. `--sandbox` isn't passed either: it would switch Codex back to its older sandbox settings, which can't deny reads.
- **Unknown settings stop the run.** `--strict-config` makes Codex refuse any `-c` override it doesn't recognise ("unknown configuration field … in -c/--config override") before it starts, so a renamed key can't silently drop part of the policy. Real Codex 0.166.0 ignored `tools.view_image` without it.
- **Features off.** Besides web search, apps, plugins, hooks, multi-agent and memories, these 0.166.0 features are on by default and are turned off (`features.<name>=false`): `view_image`, `browser_use`, `browser_use_external`, `browser_use_full_cdp_access`, `computer_use`, `in_app_browser`, `remote_plugin`, `skill_mcp_dependency_install`, `tool_suggest`. `code_mode_host` stays on: without it the model's tool calls fail closed ("code-mode host is disabled").
- **Per-run settings, never the user's.** `--ignore-user-config` skips `$CODEX_HOME/config.toml` while "authentication still uses `CODEX_HOME`", so the login keeps working without a per-run `CODEX_HOME`. Project `.codex/` layers (config, hooks, rules) load only for trusted projects and trust is recorded in the user config, so a repository's `.codex/` is skipped; the worktree is also marked untrusted explicitly, since a system config trusting the main repo would otherwise trust its worktrees ([Repo safety](#repo-safety)); `--ignore-rules` skips execpolicy `.rules` and `features.hooks=false` turns hooks off. SpoolHQ writes nothing under `~/.codex`.

### The permission profile

A writing policy (the implementer) gets Codex's `:workspace` profile plus SpoolHQ's deny list; a read-only one (the reviewer and the planner) may read only the worktree and Codex's `:minimal` runtime paths and write nothing:

```toml
# implementer (on Linux: network={enabled=true} with -c features.network_proxy=true, below)
{extends=":workspace", filesystem={"~/.ssh"="deny", …, "~/.codex"="deny"}, network={enabled=false}}
# reviewer, planner
{filesystem={":root"="deny", ":minimal"="read", ":workspace_roots"={"."="read"}, "~/.ssh"="deny", …}, network={enabled=false}}
```

The deny list is the [credential deny list](#the-credential-deny-list) plus Codex's own `~/.codex` and the `CODEX_HOME` folder when set; a worktree overlapping any of it is refused, as for Claude Code.

Codex runs its own binary again inside bubblewrap, and the standalone installer puts it in `~/.codex/packages/standalone/releases/<version>/`. When the `codex` on `PATH` resolves into a denied Codex folder, that folder isn't denied as a whole: every entry is, except the folders on the way down to the release (the same rule as for a worktree inside the SpoolHQ home; symlinks are skipped, since bubblewrap can't mount over them and their targets are denied on their own). So `auth.json`, sessions and logs stay unreadable while the release (binaries only) can run. A read-only profile also gets `"<release>"="read"`, since `:root` is denied there and `:minimal` doesn't cover it.

### The network proxy and the egress check

On Linux, Codex's network-off sandbox is a seccomp filter that refuses `sendto` on every socket, a Unix socketpair included. asyncio wakes its event loop from another thread with exactly that call and ignores the error, so anything that drives a loop from a second thread, such as Starlette's `TestClient`, hung forever (T75; decision 694). So on Linux the implementer's profile is `network={enabled=true}` with `-c features.network_proxy=true`: its commands run in a private network namespace whose only way out is Codex's proxy, which allows no domain. DNS fails, a direct connection is unreachable, the proxy answers 403, and the namespace has its own loopback (the host's services can't be reached). That rests on the proxy's deny-all default rather than on the kernel, so each implementer session starts with an **egress check** (decision 695): `codex sandbox` with the session's profile runs `spool egress-probe`, which tries a DNS lookup, a direct TCP connection and an HTTP request. If any gets out, or the check can't run, the session never starts and the run pauses with what got out or why the check couldn't run ([run loop](run-loop.md#every-role-is-checked), T129). Read-only roles keep `network={enabled=false}`. macOS keeps network off and is untested; the check runs there too and stops the run if it can't run.

### The policy mapping

| Part | Roles | How Codex enforces it |
| --- | --- | --- |
| Writes confined to the worktree | implementer | The `:workspace` profile: commands and file edits write only in the workspace root (the worktree) and the temp folders (all of `/tmp` on Linux: a real run wrote to a folder under `/tmp` outside its worktree, so a worktree in a temp folder is [refused](#refusals)); its `.git`, `.agents` and `.codex` stay read-only. Bubblewrap and seccomp on Linux, Seatbelt on macOS; Codex refuses a command it can't sandbox. |
| Read-only | reviewer, planner | A profile with no `write` entry, reads confined to the worktree and `:minimal`. A file change by a read-only run stops it (`policy not enforced: …`). |
| Approvals never asked | all | `approval_policy="never"`: nothing waits for a person and no command is escalated outside the sandbox. |
| Network off | all | `network={enabled=false}` for the agent's commands (the implementer on Linux: the [deny-all proxy](#the-network-proxy-and-the-egress-check), checked each session), `web_search="disabled"`, apps (connectors), plugins and multi-agent off; MCP servers come only from the config files SpoolHQ doesn't load, and an `mcp_tool_call` or `web_search` item stops the run. |
| Denied reads | all | Every denied path is `deny` (no reads, no writes) in the profile, enforced by the same OS sandbox. |
| Commands only inside the sandbox | all | Every command runs in the OS sandbox with network off and denied reads, and `approval_policy="never"` lets none out. |

**Same boundary, one difference.** Like a Claude Code implementer, a Codex one may run any command: it writes only to the worktree and temp folders, has no network and can't read the credential files; installs, lint and tests still run in the gates, outside the agent, before anything merges. The difference is in the read-only roles: a Codex reviewer or planner can run read-only commands where Claude Code's has no shell at all. It can't write, reach the network or read the denied files.

**A warning for a Codex reviewer or planner.** Because of that difference, `spool agents` prints a `warning` line under `codex-cli`, `spool agents --project <name>` prints one on stderr for each read-only role set to `codex-cli`, and each run logs it as a warning when it starts:

```text
warning: the reviewer uses codex-cli, which can run read-only shell commands (Claude Code's has no shell)
```

It is a warning only; nothing is refused for it.

### Refusals

`run()` checks the parts for the policy's role before starting anything, and `spool agents` shows them. A part Codex can't enforce here is refused with BackendUnavailableError, never weakened:

```text
backend 'codex-cli' can't enforce denied reads; choose another backend for the implementer role
```

| When | Parts not enforced |
| --- | --- |
| Linux without `bwrap` on `PATH` (Codex would fall back to a bundled helper that needs unprivileged user namespaces) | writes, read-only, network off, denied reads, commands only inside the sandbox |
| `/etc/codex/config.toml` sets `sandbox_mode` or `[sandbox_workspace_write]` (Codex then ignores permission profiles), or can't be read | the same |
| Native Windows: the deny rules depend on a Windows sandbox setup SpoolHQ can't check; run inside WSL2 | denied reads, commands only inside the sandbox |
| Any other OS | the sandbox parts |
| The worktree (symlinks resolved) is inside `/tmp`, `/var/tmp`, `$TMPDIR` or Python's `tempfile.gettempdir()`, where the sandbox lets the agent write anywhere | the whole run: `backend 'codex-cli' can't run in a worktree under /tmp: its sandbox can write anywhere there; set worktrees_dir outside temp folders`; `spool agents` checks `worktrees_dir` the same way (`worktrees  ok (…)` or `worktrees  no: …`) |
| Codex older than 0.166.0 | refused as too old: `Codex CLI 0.150.2 is too old; SpoolHQ needs 0.166.0 or newer (run: codex update)` |

### Events

| Codex `--json` | SpoolHQ |
| --- | --- |
| `thread.started` | `Started` (the configured model or `""`; Codex reports neither model nor tools) |
| `command_execution` item | `ToolCall` named `command_execution`, input the command |
| completed `command_execution` item | `ToolResult` with the output, `exit_code`, and `is_error` when the status isn't `completed` or the exit code isn't 0. Never a `PermissionDenied`: Codex reports no refusal in a field, and its output is not read to classify (decision 678) |
| `tool_call` item with `tool: "exec"` (Codex 0.179) | nothing when commands ran inside it (they are their own `command_execution` items); when none ran, a `ToolCall` named `exec` with `(no command)` and a `ToolResult` "Codex's exec call ended without running any command", and the runner adds a `{"type": "spoolhq.note", "item_id", "text"}` line to `transcript.jsonl` right after it, since that file is a reviewer's only record (decision 691) |
| completed `file_change` item | `ToolCall` named `file_change`, then a `FileEdit` per path inside the worktree |
| `agent_message` item | `Message`; the last one is the summary |
| `turn.completed` | `Usage` from `usage`: `input_tokens` (which includes the cached part), `output_tokens`, `cached_input_tokens`, `cache_write_input_tokens` |
| `turn.failed`, `error` | outcome `error` with the message, or `usage_limited` when it says `usage limit` |
| `reasoning`, `todo_list`, `error` items, `item.updated` | ignored (0.166.0 sends `error` items for config warnings) |
| anything else | counted in `debug.unknown_events` |

**What real Codex 0.166.0 leaves out of `--json`** (checked 2026-10-31): a command the sandbox stops from reading or writing files (`cat ~/.ssh/known_hosts`: `Permission denied`; a write to the home folder: `Read-only file system`) is not reported as an item at all, so SpoolHQ can't log those denials; the sandbox still blocks them. A blocked network call is reported as a failed command (`curl: (6) Could not resolve host`), not as a denial. Calls the model makes through code mode can be missing too, so `files_changed` and `FileEdit` are best effort for Codex; the run loop takes the changed files from git, not from them. `file_change` paths are absolute and the model is never named. `daemon/tests/fixtures/agents/codex/recorded/real_sandbox_probe.jsonl` is a redacted real stream.

### Usage, limits and cost

- **Weighted tokens**: cached input counts a tenth, as for Claude Code. OpenAI's Codex credit table puts cached input at a tenth of input for GPT-6 Sol and GPT-6 Astra and a twentieth for GPT-6.1 Sol and Terra ([pricing](https://learn.chatgpt.com/docs/pricing)); SpoolHQ uses a tenth for every model, the more conservative of the two.
- **Usage limits**: Codex documents no reset time, so a usage-limit error gives `usage_limited` with `reset_at` `None` and the run loop pauses without one.
- **Budget**: `max_tokens` is checked against each turn's usage, which Codex reports only when the turn ends, and `codex exec` is one turn: the run finishes before it can go over, then ends `budget_exhausted` and the run loop blocks the ticket (`budget used up: 18,323 of 1,000 weighted tokens` in a real run), so `budget_per_ticket.tokens` stops further attempts but not the first one. `max_turns` and `max_usd` have no Codex option and aren't enforced; `timeout_s` and `cancel` work as for Claude Code (same process handling, `process.py`; a real 8 s timeout ended a `sleep 60` run `timed_out` after 8.5 s with nothing left running).
- **Cost**: `cost_micro_usd` is always `None`; Codex reports none.

### Environment, detection and endpoints

- The `codex` process gets the [environment allowlist](#the-environment-allowlist) plus the variables Codex documents: `CODEX_HOME` (where its login lives) and `CODEX_CA_CERTIFICATE`, and `npm_config_verify_deps_before_run=false`. `OPENAI_API_KEY` and `CODEX_API_KEY` are never passed; log in with `codex login --with-api-key` instead. `shell_environment_policy.ignore_default_excludes=false` removes variables named like `KEY`, `SECRET` or `TOKEN` from the agent's commands.
- `detect()` runs `codex --version` and `codex login status` (exit 0 when logged in; `ChatGPT` means `subscription`, `API key` means `api`) as argument lists in a temp folder, with a 15 s timeout and the same environment.
- A role that [names an endpoint](#a-project-names-an-endpoint) becomes the provider `spoolhq_<name>` and wins over `base_url`.
- A custom `base_url` becomes the per-run model provider `spoolhq` with `env_key="SPOOLHQ_ENDPOINT_TOKEN_CODEX_CLI"`; `requires_openai_auth` stays false, so the ChatGPT login isn't sent there, and the token follows the [custom-endpoint rule](#a-custom-endpoint-never-gets-your-login). Codex speaks only the Responses API (`wire_api = "responses"`); for Ollama use `base_url: http://localhost:11434/v1`. `model` becomes `--model`.

### Codex: known limits

- **Codex reports no denials.** It has no structured refusal: what its sandbox stops shows up, if at all, as a failed command with an exit code, and Codex 0.166.0 leaves commands stopped on the file system (a write outside the worktree, a `~/.ssh` read) out of `--json` entirely. Codex 0.179.0 also replaces some commands' output with `Command denied by sandbox` by its own keyword heuristic, which hides a real failure's output. SpoolHQ records every one as a failure (decision 678); the sandbox still blocks what it blocks.
- **The token budget can't stop a turn.** Codex reports usage only when its turn ends, and `codex exec` runs one turn, so `budget_per_ticket.tokens` stops further attempts (the ticket is blocked) but not the current one. The timeout (`timeout_s`) and cancel are what stop a run mid-way.
- **Only the standalone install was checked.** The real check used Codex from the standalone installer (`~/.codex/packages/…`). A Codex installed with npm runs a native binary from another package folder; whether a read-only profile can start it is unchecked.

## Claude Agent SDK (`claude-agent-sdk`)

`AgentSdkRunner` runs the [Claude Agent SDK for Python](https://code.claude.com/docs/en/agent-sdk/python) with an Anthropic API key, for users without a Claude subscription. It returns the same events and `RunResult` and passes the contract suite. Checked on 2026-10-31 against `claude-agent-sdk` **0.2.176** (MIT, pinned in `daemon/pyproject.toml`), which bundles Claude Code **2.1.316**, and the docs at https://code.claude.com/docs/en/agent-sdk/python, https://code.claude.com/docs/en/agent-sdk/overview, https://code.claude.com/docs/en/headless and https://code.claude.com/docs/en/authentication.

**It needs the Claude Code binary, and brings its own.** The SDK is a library that runs the Claude Code CLI; the wheel ships it in `claude_agent_sdk/_bundled/`. SpoolHQ uses that one (or `claude` on `PATH` if it is missing), and `spool agents` shows both versions.

**The same process as the Claude Code adapter.** The SDK's own transport starts the CLI with the daemon's whole environment (`ClaudeAgentOptions.env` is merged on top of it), so SpoolHQ hands `query()` its own `Transport` (a public SDK interface) that starts the CLI with the [Claude Code command line](#the-command-line) and the [scrubbed environment](#the-environment-allowlist), plus `--setting-sources=` (the SDK's `setting_sources=[]`) and `--input-format stream-json`. The four policy layers are therefore the same, and so is the `init` check. The SDK still runs its control protocol over that transport: the prompt goes to the CLI's stdin as a stream-json message (never argv), and the `PreToolUse` hook below is called for every tool use. Every stdout message is tapped before the SDK parses it, so `ClaudeStreamParser` sees exactly what it sees for the CLI adapter, and `on_raw` gets it for the transcript.

### The API key, and never a subscription login

- The key comes from `ANTHROPIC_API_KEY` in the daemon's environment, else the OS keychain (`spool secrets set anthropic`: hidden prompt, service `spoolhq`, key `anthropic`). It is never read from a file or argv and is put only into the environment of that run's CLI process; the sandbox keeps it from the agent's commands.
- Without one, nothing starts:

  ```text
  backend 'claude-agent-sdk' needs an API key; run spool secrets set anthropic
  ```

- **A stored claude.ai login is never used.** Each run gets a fresh, empty `CLAUDE_CONFIG_DIR` (removed afterwards, and denied to the agent's commands). Claude Code keeps its login under that folder (`.credentials.json` on Linux and Windows, and the macOS Keychain entry is keyed to it), so there is no login to find; it also means none of the user's settings, hooks, MCP servers or memory load and nothing is written to `~/.claude`. The key outranks any login anyway ("In non-interactive mode (`-p`), the key is always used when present"), and `init` must report `apiKeySource: "ANTHROPIC_API_KEY"`, or the run stops with `policy not enforced: init reports key source …`. Checked on this machine with Claude Code 2.1.316 and a stored claude.ai login: with the empty config folder and no key it answers `Not logged in · Please run /login`.
- `--bare` would also skip the login, but real 2.1.316 under `--bare` offered only Bash, Edit and Read (no Write, Glob or Grep) and never called the SDK's hook, so it is not used.
- A custom `base_url` gets the [endpoint token](#a-custom-endpoint-never-gets-your-login) as `ANTHROPIC_AUTH_TOKEN` (the dummy for localhost, `SPOOLHQ_ENDPOINT_TOKEN_CLAUDE_AGENT_SDK` or `spool secrets set endpoint:claude-agent-sdk` otherwise), never the API key; billing is then `unknown`. `model` becomes `--model`.

### The policy per role

Every part is enforced by Claude Code's own options (as for `claude-code-cli`) and again by the hook. All of them need the OS sandbox, so the backend is refused where Claude Code's sandbox can't run (native Windows, Linux without `bwrap` and `socat`), with T30's message: `backend 'claude-agent-sdk' can't enforce …; choose another backend for the <role> role`.

| Role | Tools (`--tools`, exact in `init`) | Writes | Bash |
| --- | --- | --- | --- |
| implementer | Read, Edit, Write, Glob, Grep, Bash | inside the worktree only | any command, inside the sandbox |
| reviewer, planner | Read, Glob, Grep | none | none |

**The hook** (`check_tool`, registered for every tool with `HookMatcher(matcher=None)`) returns `permissionDecision: "deny"` with a reason, or nothing, in which case Claude Code's own rules still decide (it never returns `allow`). It denies:

- any tool outside the role's list (web fetch and search, MCP tools, subagents);
- a file tool whose path (absolute, `~/…` or relative to the worktree, symlinks resolved) is under a denied path (`~/.ssh`, the credential folders, `~/.claude*`, the SpoolHQ home: reads too) or outside the worktree; a `Glob` pattern that is absolute or has `..`;
- a Bash call without a command, and any that asks to run outside the sandbox (`dangerouslyDisableSandbox`). Which command it is doesn't matter (T132).

If the check itself raises, the call is denied. Each denial goes through the parser: a `PermissionDenied` event with the hook's reason, a warning in the log, and an entry in `denials` (Claude Code then also lists it in the result's `permission_denials`, counted once). Checked before T132 against real 2.1.316 with a local stand-in API that scripted the model's calls: `just test; curl x`, `cat ~/.ssh/known_hosts` and a `Read` of `/etc/hostname` were denied by the hook, the `Write` of `hello.txt` and `just test` ran, and a reviewer's `init` listed exactly Glob, Grep and Read. That stream is `daemon/tests/fixtures/agents/claude/recorded/agent_sdk_run.jsonl`.

### Usage, budget and errors

- Tokens and `total_cost_usd` come from the same stream as for Claude Code; billing is `api`, so `cost_micro_usd` is recorded.
- `budget_per_ticket.usd` becomes `--max-budget-usd`: Claude Code stops the run (`error_max_budget_usd` → `budget_exhausted`) once its cost estimate passes it, checked after each turn (a real 2.1.316 run stopped after its first turn). The estimate can overshoot by up to one turn. `max_turns` is `--max-turns`; `max_tokens`, the timeout and cancel are enforced by the runner as for the other adapters.
- **A line the SDK can't parse.** The SDK (0.2.176) parses each non-control line inside `query()`. A line it rejects raises `MessageParseError`, which ends the message iterator. Once, that raced the result line and lost it (DECISIONS 285). SpoolHQ's transport now runs the SDK's own `parse_message` on each line first, in stdout order. A line it rejects still goes to SpoolHQ's stream parser (and the policy checks) and the transcript, but is withheld from the SDK. It is reported as a `StreamWarning` event with the line cut to 500 characters, and the run reads on to its result. If the withheld line is the result itself, the transport closes the CLI's stdin, as the SDK would have. With no result at all, the error names the parse error, e.g. `Claude Code output could not be parsed: Missing required field in assistant message: 'model' (line 14)` (the stdout line, counting the control protocol). The Codex adapter needs none of this: it reads its own JSON lines in one loop, counting bad JSON as `invalid_lines` and malformed events as unknown.
- Rate-limit and overload errors are retried by Claude Code itself (`api_retry` events, reported as `RateLimit(status="retrying")`), as the SDK documents. A billing or quota error (`billing_error`, "credit balance", "usage limits", "quota") is outcome `error`, never a pause, since an API key has no reset time: `the Anthropic API refused the key for billing or quota (…); add credit or raise the limit at https://platform.claude.com, then retry the ticket`.

### Agent SDK: testing and known limits

- Tests drive the real SDK client against `daemon/tests/services/agents/fake_sdk_cli.py`, a stand-in CLI that speaks the SDK's control protocol: it answers `initialize`, asks the hook before each recorded tool call (turning a denial into the error Claude Code returns), writes allowed `Write`s, and records argv, environment names, the key's SHA-256 and the prompt. The contract suite and a run-loop ticket (`tests/services/runloop/test_model.py`) run through it.
- The opt-in real run uses your API key and costs a few cents: `SPOOLHQ_REAL_BACKENDS=agent-sdk uv run --directory daemon pytest -m real_agent`. It is skipped, saying why, without the variable or a key. It has not been run yet (no key on the machine this was written on).
- The custom transport relies on the SDK's `Transport` class, which the SDK says may change in any release; the version is pinned.

## The fake runner

`FakeRunner(transcript, *, name="fake", stall_s=0, delay_s=0, cycle=False, render=None)` replays a recorded stream-json file through the same `ClaudeStreamParser` and calls the same callbacks (with the same tool check, read-only included), so tests can drive agent runs without a model or network. For a `Write` inside the worktree it writes the given content, so file effects can be tested; a `Write` outside it is not performed and ends the run as `error` (`policy not enforced: write outside the worktree: <path>`). Given a list of transcripts, each `run()` replays the next one and a run past the end raises (or starts again with `cycle`), so retries can be tested; `delay_s` waits between messages and `render(prompt, text)` rewrites a transcript before it is replayed (both used by the [dev fake runner](testing.md#watching-a-run-without-a-model)); `calls` holds each run's prompt and policy. Its `detect()` reports installed, logged in, `subscription`, enforceable. Transcripts live in `daemon/tests/fixtures/agents/claude/`; `recorded/real_run.jsonl` is an anonymised recording of the opt-in real run below.

The adapter itself is tested end to end with `daemon/tests/services/agents/fake_claude.py`, a stand-in `claude` binary that records its argv, environment and stdin and prints a scenario.

**The contract suite** (`tests/services/agents/test_contract.py`) is one parametrised file every adapter must pass: a run that creates a file, a denied command reported and logged, a usage-limit pause with its reset time, a timeout, a cancel, and usage reported and weighted (cache reads count a tenth toward `max_tokens`). It runs over a list of `AdapterCase`s: the Claude Code adapter through the fake binary and the recorded transcripts, the Codex CLI adapter through the same binary as `codex` and the transcripts in `daemon/tests/fixtures/agents/codex/` (hand-built from the documented event format and checked against real 0.166.0 output, which `recorded/` holds; its denial is reported as `command_execution` and its usage limit has no reset time), and `FakeRunner` (whose `stall_s` makes it hang like a stuck agent, so timeout and cancel apply). A new adapter adds one entry. Two Claude-only cases replay `credits_required.jsonl`, CLI 2.1.336's rejection of its default model: without a model the adapter must not start the CLI, and the rejection must be an `error` naming the model, never a pause (T81). `tests/services/runloop/test_model.py` also runs a ticket end to end through the run loop with Codex as implementer and reviewer.

**The real run** (`tests/services/agents/test_real_run.py`, marker `real_agent`) uses the installed `claude` and your subscription. It is skipped unless `SPOOLHQ_REAL_AGENT=1` and `claude auth status` says you are logged in:

```sh
SPOOLHQ_REAL_AGENT=1 uv run --directory daemon pytest -m real_agent
SPOOLHQ_REAL_AGENT=1 SPOOLHQ_RECORD=1 uv run --directory daemon pytest -m real_agent   # also re-record
```

The Codex real run (`tests/services/agents/test_codex_real_run.py`) uses the installed `codex` and is skipped unless `SPOOLHQ_REAL_BACKENDS` lists `codex` and `codex login status` succeeds:

```sh
SPOOLHQ_REAL_BACKENDS=codex uv run --directory daemon pytest -m real_agent
```

On 2026-10-31 with Codex 0.166.0 and a ChatGPT login it passed in about 6 s: one turn, 35,872 input tokens (23,424 cached) and 246 output, 15,036 weighted.

## `spool agents`

Lists the detected backends (with `--project <name>`, the roles instead; see [roles](#roles-and-backends)). For Codex it also shows, per role, which policy parts it enforces here:

```text
claude-code-cli
  installed  yes (2.1.302)
  login      yes (claude.ai, subscription, saved login)
  policy     yes (enforceable)

codex-cli
  installed  yes (0.166.0)
  login      yes (chatgpt, subscription)
  policy     yes (enforceable)
  planner      read-only yes, approvals never asked yes, network off yes, denied reads yes, commands only inside the sandbox yes
  implementer  writes confined to the worktree yes, approvals never asked yes, network off yes, denied reads yes, commands only inside the sandbox yes
  reviewer     read-only yes, approvals never asked yes, network off yes, denied reads yes, commands only inside the sandbox yes
```

For the Agent SDK it shows the SDK and Claude Code versions, whether a key is set (never the key) and the parts per role:

```text
claude-agent-sdk
  installed  yes (0.2.176, bundled Claude Code 2.1.316)
  login      yes (api key from keychain, api)
  policy     yes (enforceable)
  planner      read-only yes, approvals never asked yes, network off yes, denied reads yes, commands only inside the sandbox yes
  implementer  writes confined to the worktree yes, approvals never asked yes, network off yes, denied reads yes, commands only inside the sandbox yes
  reviewer     read-only yes, approvals never asked yes, network off yes, denied reads yes, commands only inside the sandbox yes
```

Without a key the login line reads `no (run: spool secrets set anthropic)`.

It exits 0 even when nothing is installed; the output then says how to install each CLI and log in ([Claude Code](#claude-codes-login), `codex login`).

## Repo safety

A repo is untrusted: it may carry its own agent settings, hooks, MCP servers and git config, and the implementer writes files into the worktree. Nothing in it may loosen SpoolHQ's per-run limits (T42).

**What each adapter reads from the working folder**, from its docs and `--help`, and how it is excluded:

| Backend (version checked) | File | Effect | Excluded by |
| --- | --- | --- | --- |
| `claude-code-cli` (Claude Code 2.1.328) | `.claude/settings.json`, `.claude/settings.local.json` | permissions, `defaultMode`, env, plugins, `apiKeyHelper`, MCP approval | `--restricted` (ignores user, project and local settings files) and `--setting-sources=` (no source at all) |
| | hooks in those files (and in plugins they enable) | run commands | the same, plus `disableAllHooks: true` in SpoolHQ's `--settings` |
| | `.mcp.json` | adds MCP servers (tools that run code) | `--strict-mcp-config` with no `--mcp-config`; `mcp__*` in `--disallowedTools` |
| | `.claude/skills/`, `.claude/agents/`, `.claude/commands/` | skills can carry `allowed-tools`, subagents their own tools, hooks and MCP servers | the `Skill` and `Agent` tools aren't in `--tools`, so none can be invoked |
| `claude-agent-sdk` (claude-agent-sdk 0.2.176, bundled Claude Code 2.1.316) | all of the above | as above | the same command line (`build_argv`), plus the SDK's `setting_sources=[]` (also `--setting-sources=`) and its own empty `CLAUDE_CONFIG_DIR` |
| `codex-cli` (Codex CLI 0.166.0) | `.codex/config.toml` | sandbox, approvals, `mcp_servers`, `notify`, profiles, providers | loaded only for a trusted project: `--ignore-user-config` drops the user config where trust is stored, and `-c projects={"<worktree>"={trust_level="untrusted"}}` beats a system config that trusts the main repo (checked by hand: with the main repo trusted, a worktree's `.codex/config.toml` loaded; with the override, it didn't); every policy key is also a `-c` override, which wins over any config file |
| | `.codex/hooks.json` | run commands | untrusted project, and `features.hooks=false` |
| | `.codex/rules/*.rules` | execpolicy allow rules | untrusted project, and `--ignore-rules` |

Checked by hand with Claude Code 2.1.328 and no model (the base URL pointed at a closed port): in a folder whose `.claude/settings.json` had a `SessionStart` hook and whose `.mcp.json` started a server, both wrote their marker with plain `claude -p`, and neither did with SpoolHQ's flags.

**Read only as instructions, allowed to stay:** `CLAUDE.md`, `CLAUDE.local.md`, `.claude/rules/*.md` (Claude Code); `AGENTS.md`, `AGENTS.override.md` and skills under `.agents/skills/` (Codex, whose scripts the agent can only run through its sandboxed shell). They grant no permission.

**A backend that can't exclude a file is refused.** A runner lists any repo settings it would still load in `unexcluded_settings` (fnmatch patterns; the real backends have none, `FakeRunner(unexcluded_settings=…)` simulates one). Before each attempt starts, the run loop checks the worktree for the implementer and the reviewer, and the planner checks the repo, with `repo_settings.refusal`: a match blocks the ticket (or fails the plan) with "This repo has agent settings SpoolHQ can't override for <backend>: <file>", before any agent starts. There is no weaker fallback.

**The agent can't plant settings.** After each commit of an attempt, any file under a `.claude/` or `.codex/` folder (at any depth) or named `.mcp.json` that the branch adds or changes since its base (`git diff base...HEAD`), or that sits git-ignored in the worktree, fails the attempt's `policy` step with "The agent changed agent settings: <file>" and blocks the ticket before gates and review. Settings already on main are the repo's, not the agent's, and don't count.

**SpoolHQ's git calls never run repo hooks.** Every git command goes through `services/git/runner.py`'s `run_git` (argument list, no shell), which adds `-c core.hooksPath=<home>/hooks-disabled` (an empty folder SpoolHQ owns) to each call, so commit, merge, rebase, checkout and `worktree add` in a worktree or the main repo fire none of the repo's hooks, wherever its `core.hooksPath` points. A test greps `src/` for any other way to start git. The gates do the checking instead.

## Known limits

- **Codex: permission profiles are beta**, and Codex sends no `init`-like message, so SpoolHQ can't check up front that the profile took effect; it relies on the refusals above and stops a run whose stream shows a turned-off tool or a read-only file change. Codex's denials are recognised from command output, best effort.
- **Codex itself may write under `CODEX_HOME`** (refreshing its login, its own state); SpoolHQ never does.

- **Sandboxed commands can still read files not on the deny list.** The sandbox restricts writes and network, not reads in general; a test the agent writes can read other files in your home folder. It cannot send them anywhere (no network) or write them outside the worktree and the temp folder, but it could copy them into the worktree, where they would end up in the diff. Docker isolation (later phase) closes this.
- **`files_changed` comes from the file tools.** A file changed, moved or deleted by a command is not in it, and has no edit event in the live view; the run loop takes the files changed from git instead.
- **Placeholders during a run.** While a command runs, `git status` in the sandbox can list files that aren't in the worktree (`.bashrc`, `.gitconfig`, `.vscode`, …): Claude Code mounts them to write-protect those names. Of the names above, one the agent legitimately creates as an empty file is lost at cleanup.
- **A temp folder is writable.** Sandboxed commands may write to Claude Code's temp folder (`$TMPDIR` in the sandbox, `/tmp/claude-<uid>`), which other processes of yours can read, and to the per-run cache folder.
- Claude Code's `permission_denied` messages are best-effort; the result's `permission_denials` is the complete list, and the parser reports a denial found only there too.
