### T78 · Define OpenAI-compatible endpoints in app settings

Define custom OpenAI-compatible endpoints once per machine, in application settings, each with a Test that checks it answers and can call tools. *Depends on: T27, T30, T82 · 2.5 h*

Today a project picks a backend from a fixed set, each with a shipped model catalog, and there is no way to reach a model outside one. This ticket adds a named list of endpoints (a local llama.cpp, Ollama or vLLM server, or any hosted OpenAI-compatible provider) to **application settings**. A project will later name an endpoint and nothing more (T84), so `project.yaml` never holds a URL or a key. Claude Code, Codex and the Agent SDK keep working as they do.

Two facts from the Codex documentation shape this, to verify on the installed version first: a custom provider is `[model_providers.<id>]` with `name`, `base_url`, `env_key` (the name of a variable, never the key) and `wire_api`, and the ids `openai`, `ollama` and `lmstudio` are reserved. A project-local `.codex/config.toml` ignores `model_provider` and `model_providers` and prints a warning. So T84 passes them as `-c key=value` overrides and never writes a Codex config file; this ticket only stores what T84 needs.

- **The record**: `name` (required, unique, `[a-z0-9_-]`, since T84 derives a Codex provider id from it), `base_url` (required, the API root), `wire_api` (`chat` or `responses`, defaulting to `responses`, since Codex refuses `chat`: decision 606), optional `label`. The API key is not a field.
- **Validation at the door**: `base_url` scheme http or https, a host, no userinfo, no control characters, quotes, backslashes, newlines or `#`; plain http only to a literal loopback host, with an error saying so. T84 passes these values through `-c`, which Codex parses as TOML, so this is the first of two defences (T84's escaping is the second). A comment where the validator lives says so.
- **Storage**: one entry per endpoint in the application settings, with a byte-identical ruamel.yaml round trip. Nothing is written into any project.
- **The key**: in the OS keychain under an account derived from the name, through the existing keychain helper (read, write, delete). Never in a file, argv, a log or an error. The UI writes it and never reads it back. A local server still needs a non-empty placeholder. Deleting an endpoint deletes its key. The key is redacted from every error and from the Test result.
- **Test**: two probes, each reported as icon + label. **Reachable** fetches the model list and shows the names; a server that lists none is reachable with no list. **Calls tools** sends one completion that declares and requires a single trivial tool; prose instead of a tool call reads "this endpoint answers but cannot call tools, so a run would fail". Each probe has a 3 s timeout. The last result (per probe, models, time) is kept on the endpoint.
- **Settings UI**: an Endpoints section in the application Settings, in the existing slice: list, add, edit, delete, the four fields, a write-only key field, Test with both results and the last-tested time. Empty, loading and error states. Test stays disabled, and says why, until name and base URL are filled. Delete asks first and says the key goes too.
- **CLI and docs**: `spool endpoints` (label, wire API, last test) and `spool endpoints test <name>`. `docs/agents.md` explains why endpoints are app-level, the `wire_api` default, where the key lives and the placeholder note.
- Out of scope: everything in T84 (no project dropdown, no change to how a run starts, no `-c` building, no resolving a project's endpoint), a second coding harness, any change to Claude Code or the Agent SDK, and a shipped model catalog for endpoints.

Done when:

- [ ] Endpoints are defined, edited and deleted in application settings, and nothing about them is written into a project
- [ ] `base_url` and `name` validation refuses every listed case
- [ ] The key is in the keychain, is never read back into the UI, and goes when the endpoint goes
- [ ] Test reports Reachable and Calls tools separately, as icon + label, at a 3 second timeout
- [ ] An endpoint that answers but cannot call tools is reported as such
- [ ] `spool endpoints` and `spool endpoints test <name>` work, and `docs/agents.md` covers endpoints
- [ ] Plan.md, the T78 file and the new T84 file are in place and the totals are updated
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**T78 · Define OpenAI-compatible endpoints in app settings.** Verified first on Codex 0.166.0, against a dummy local server with a throwaway `CODEX_HOME`: `-c model_provider=<id>` plus `-c model_providers.<id>.{name,base_url,env_key,wire_api}` work, and the request went to `<base_url>/responses` with `Authorization: Bearer <the env_key variable's value>`. A `[model_providers.ollama]` override stops Codex: "model_providers contains reserved built-in provider IDs: `ollama`. Built-in providers cannot be overridden." A trusted project's `.codex/config.toml` setting both keys is ignored, with "warning: Ignored unsupported project-local config keys in …/.codex/config.toml: model_provider, model_providers. If you want these settings to apply, manually set them in your user-level config.toml." The surprise: `wire_api="chat"` stops Codex with "`wire_api = "chat"` is no longer supported. How to fix: set `wire_api = "responses"`". With the user, the default became `responses` (decision 606).

Daemon: `services/endpoints` holds the record (`EndpointFields`: `name`, `base_url`, `wire_api`, `label`), the validator with its TOML comment (608), and storage in `<home>/endpoints.yaml` through the `yaml_io` round-trip helpers, because the app config is TOML, not YAML (607). `services/endpoints/probe.py` runs Reachable and Calls tools with `TIMEOUT_S = 3.0`, appending paths to `base_url` as Codex does, and redacts the key from every message. `services/secrets` gained read, store and delete for `endpoint-key:<name>` (609). Routes are under `/api/settings/endpoints` (list, add, edit, delete, test). Test takes the form's values, and the result is kept only on the saved endpoint it matches (610). `spool endpoints` and `spool endpoints test <name> [--model]` run locally, like `spool agents`, and the test exits 1 when a probe fails.

Desktop: Settings → Agents ends with a Custom endpoints section (`EndpointsSection.tsx`, `EndpointForm.tsx`, `model/endpoints.ts`): list, add, edit, delete behind a `ConfirmDialog`, a write-only key field, Test with both probes as icon + label, and the last test time. Calls are plain functions, not mutations, so a typed key never sits in TanStack's cache.

Not done: the ticket's "15 seconds in the probe code" is CLI detection, not the probe, and was left alone (611). `wire_api="chat"` was not tried against a real local server; only Codex's refusal of it was observed. The probes were exercised against fakes, not a real llama.cpp, Ollama or vLLM. Phase 4's prose still says twenty-three tickets where the table has 25. Decisions 606–611.
