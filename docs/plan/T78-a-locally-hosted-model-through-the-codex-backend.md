### T78 · A locally hosted model through the Codex backend

Run the implementer on a local model by configuring the Codex backend, with the policy still enforced. *Depends on: T27, T30 · 2 h*

Codex's custom-provider configuration takes a `base_url`, so any server speaking the OpenAI-compatible API — Ollama, LM Studio, llama.cpp's server, vLLM — can back it. `ollama` and `lmstudio` are reserved built-in provider ids, and there is also an `--oss` mode with an `oss_provider` setting. Nothing in SpoolHQ's run loop, policy translation or gate handling changes.

The security property that decides this: Codex ignores the keys that matter when they appear in a project-local `.codex/config.toml`, and warns at startup — `model_provider`, `model_providers`, `openai_base_url`, `chatgpt_base_url`, `profile`, `profiles`, `notify` among them. Its documentation states that project config cannot override settings that redirect credentials, change provider auth or select profiles. That is T42's requirement enforced upstream: a repository SpoolHQ is working in cannot point the agent at a different model or endpoint. Verify it against the installed version and record the version you verified it on.

- `project.yaml`'s Codex backend settings accept a provider id, a model, a base URL and a context window, and SpoolHQ writes them into the per-run config it already generates for Codex. Never into the user's own `~/.codex/config.toml`.
- Use a provider id of your own, not a reserved one: defining `[model_providers.ollama]` by hand is reported to stop Codex at startup, since that id is built in. Use something like `spoolhq_local`.
- **Headless behaviour is the first thing to test.** `codex exec` is the mode the adapter drives, and it is documented to exit with an error rather than prompt when no local provider is resolved. The provider must be fully determined by the config SpoolHQ writes, with nothing left to a prompt.
- **Settle the wire API by test.** Examples for local providers use `wire_api = "responses"`, but a local server may implement only chat completions. Test the configured endpoint for both, record which the chosen server supports, and configure accordingly rather than assuming.
- Local models are slow and have small windows, so set the idle-stream timeout and the context window explicitly, and surface both in `project.yaml` with defaults that do not silently truncate the context pack. A context window smaller than the rendered prompt must be a clear refusal before the run starts, not a mid-run failure.
- Plain http only for localhost, as T27 already requires. A local provider needing no OpenAI authentication must not trigger a sign-in path.
- `spool agents` reports the backend, the configured endpoint and the model, and whether the endpoint answers.
- Out of scope: no new adapter, no change to the run loop, no change to policy translation, and no attempt to make a small local model produce good work. This ticket proves the plumbing and the policy, not the quality.

Done when:

- [ ] A trivial ticket runs implement, gates and review end to end on the Codex backend against a locally hosted endpoint, with no OpenAI credential present
- [ ] Worktree-only file access and the command allowlist are both enforced on that run, each demonstrated by a denied attempt
- [ ] A `.codex/config.toml` placed in the worked-on repo cannot change the model, the provider or the endpoint for the run; the Codex version this was verified on is recorded
- [ ] The wire API the local server supports is established by test, not assumption, and recorded
- [ ] A prompt larger than the configured context window is refused before the run starts, naming both sizes
- [ ] A non-localhost plain-http endpoint is refused
- [ ] `spool agents` shows the local backend, its endpoint and its model, and whether it answers
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
