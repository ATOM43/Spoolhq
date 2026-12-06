### T84 · A project picks an endpoint and runs use it

Let a project's agent config name an endpoint defined in application settings (T78) and a model from it, and have Codex runs use it. *Depends on: T78 · 3 h*

- **The project setting.** A role's agent config gains an endpoint name and a model. `project.yaml` stores only those two strings: no URL, key, wire API or label. A project on a built-in backend is unchanged.
- **Resolution, refusing rather than falling back.** When a run starts, the named endpoint is resolved against this machine's `endpoints.yaml`. The run is refused, with the reason in the UI and the CLI, when the endpoint isn't defined here (naming it, and saying to define it in Settings → Agents on this machine), when its `wire_api` is `chat` on Codex (Codex accepts `responses` only), or when no key is found. Never a built-in backend, another endpoint or a default model instead.
- **The Codex invocation.** For a Codex role naming an endpoint, argv gains `-c model_provider=spoolhq_<name>`, `-c model_providers.spoolhq_<name>.{name,base_url,env_key,wire_api=responses}` and the model. Each value is TOML-escaped by one tested helper, behind T78's base-URL validator. A provider id colliding with `openai`, `ollama` or `lmstudio` is refused at validation. An optional context window per model becomes `model_context_window`, omitted when unset. Sandbox and approval flags stay byte-identical to the non-endpoint path, asserted argv to argv. No Codex config file is written.
- **The key.** Read at run time from `SPOOLHQ_ENDPOINT_KEY_<NAME>`, then the keychain entry `endpoint-key:<name>`, and set in the child's environment only, under a generated variable. Never argv, a file, a log or an error message. A keychain that is unavailable, rather than empty, is named in the error with the variable to set instead.
- **Project Settings.** Each role gets an endpoint dropdown of this machine's endpoints and a model dropdown from the selected endpoint's stored list, the last test result as icon + label, and an optional context-window field. A saved endpoint that is gone shows as an error by name, with the run refusal's words, and stays selected. A `chat` endpoint is shown as unusable with Codex and can't be chosen. Empty, loading and error states for both dropdowns; the model dropdown is disabled until an endpoint is chosen, and says why.
- **The 404 message.** A 404 from the responses route says the server doesn't serve it and needs updating or a translating proxy, instead of the generic failure.
- **CLI and docs.** `spool agents` shows each role's endpoint, model and resolution state. `docs/agents.md` covers naming an endpoint, why `project.yaml` holds only the name and model, the refusals, the environment-variable key source, and the `responses`-only constraint with Codex's message.
- Out of scope: a second coding harness, T79's unusable-backend surface, Claude Code and the Agent SDK, the probes beyond the 404, `command_refusal`'s prefix matching.

Done when:

- [ ] A project names an endpoint and a model per role, and `project.yaml` holds nothing else about it
- [ ] A run through a custom endpoint works, with the six arguments and the id `spoolhq_<name>`
- [ ] Every `-c` value is TOML-escaped by a tested helper
- [ ] Sandbox and approval flags are byte-identical to the non-endpoint Codex path
- [ ] A missing endpoint, a `chat` endpoint on Codex and a missing key each refuse the run with their own message, and nothing falls back
- [ ] The key resolves from the environment variable or the keychain, and a broken keychain names the variable
- [ ] Reserved provider ids are refused at validation
- [ ] A 404 on the responses route reports that route specifically
- [ ] Project Settings has both dropdowns with their states, the test result, and the two error cases
- [ ] `spool agents` and `docs/agents.md` cover it
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**T84 · A project picks an endpoint and runs use it.** `agents.<role>` gains `endpoint: <name>` beside `model`; nothing else about the endpoint enters `project.yaml`, which round-trips byte-identically (612). The context window the ticket asked for is per model on the endpoint (`context_windows` in `endpoints.yaml`), set from the project's Settings through `PUT /api/settings/endpoints/{name}/context-window`, because it is the server's setting and the ticket kept `project.yaml` to two strings. To stay under 500 lines, `project.yaml`'s agents section moved to `services/projects/agent_settings.py`.

Daemon: `services/endpoints/resolve.py` resolves a role's endpoint and refuses (not defined here, `chat` on Codex, no key, not Codex, no model), each with its own message. `RunLoop.start` checks every role before a run row or worktree exists; `Agents.runner_for` returns a `RefusedRunner` for a refused role, so resumed and planning runs refuse too (613). `codex_config.toml_string` escapes every `-c` value from stored or typed text and replaces the JSON-based `_toml`, which left DEL raw; the endpoint adds `model_provider`, the four `model_providers.spoolhq_<name>.*` keys, `--model` and, when set, `model_context_window`; sandbox and approval overrides are compared argv to argv for a writing and a read-only role; reserved provider ids are refused by the endpoint validator, tested by patching the id function (614). The key comes from `SPOOLHQ_ENDPOINT_KEY_<NAME>`, then the keychain; a raising keychain names the variable; the child gets it under that name only, and the runner redacts it from the result (615). Calls tools reports a 404 on `/responses` specifically; the ticket placed this in Reachable, which only asks `/models` (616). `spool agents --project` shows `<name> (resolved)` or `(refused: <reason>)`.

Desktop: a Codex role has "runs through": its own login, or a custom endpoint, with an endpoint dropdown (chat ones disabled, a gone one kept and named with the refusal's words), a model dropdown disabled until an endpoint is chosen, the last test as icon + label, and the context window with its own Save (`EndpointFields.tsx`).

Tried for real against llama-swap on this machine (`http://127.0.0.1:11434/v1`, `qwythos-coder`, key from the env var): Codex 0.166.0 accepted every override under `--strict-config` and sent the request to `/v1/responses`, where llama.cpp answered HTTP 500, `Jinja Exception: System message must be at the beginning.` Codex sends instructions plus a `developer` message, and this model's chat template allows one system message, first. So the SpoolHQ path is checked up to the server; no agent turn completed. That is the server's template, not this ticket. `keyring` here returns `None` for a missing entry with the secret service, and raises `NoKeyringError` without one; both paths are tested. Decisions 612–616.
