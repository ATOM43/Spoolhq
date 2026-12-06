### T84 · A project picks an endpoint and runs use it

Let a project's agent config name an endpoint defined in application settings (T78) and a model from it, and have Codex runs use it. *Depends on: T78 · 2 h*

- A project's agent config names an endpoint and a model from it, nothing more: no URL or key in `project.yaml`.
- The Codex adapter builds the `-c model_provider=…` and `-c model_providers.<id>.*` overrides from the endpoint, with TOML-safe escaping. This is the second defence behind T78's validation. The provider id is derived from the endpoint name and never one of Codex's reserved ids (`openai`, `ollama`, `lmstudio`). No Codex config file is written, neither `~/.codex/config.toml` nor a project's `.codex/config.toml`.
- The key reaches the child process only through its environment, under the variable `env_key` names. Never argv, a file or a log.
- A project naming an endpoint this machine does not define refuses to start, with a message naming the missing endpoint. It never falls back silently to another backend or endpoint.
- Sandbox and approval flags stay byte-identical to the non-custom Codex path.
- Codex 0.166.0 refuses `wire_api = "chat"` (decision 606). An endpoint saved as `chat` is refused for Codex before the run starts, with a message saying so.

Done when:

- [ ] A project names an endpoint and a model, and a Codex run uses them through `-c` overrides only
- [ ] A value with a quote or newline can't open another config key, shown by a test of the built argv
- [ ] The key is in the child's environment only, never in argv or a log
- [ ] A missing endpoint refuses the run, naming it, with no fallback
- [ ] Sandbox and approval flags are byte-identical to the non-custom path
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
