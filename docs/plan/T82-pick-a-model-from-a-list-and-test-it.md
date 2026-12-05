### T82 · Pick a model from a list, and test it

Turn each role's free-text model into a list of suggestions with a Test button, so a typo or an empty model shows before a run refuses to start. *Depends on: T47, T27, T81 · 3.5 h*

- Daemon: `GET /api/projects/{name}/agents/models?backend=&base_url=` returns suggestions and where they came from. A custom endpoint's list is fetched live from its models route (plain http only to localhost, a short timeout, a brief cache); a dead endpoint is an empty list with a reason, not an error. Codex and Claude get a versioned list shipped in the package, with no network call, refreshed by app releases through the existing update feed.
- A model outside every list is always valid: the list suggests, it never restricts.
- Daemon: `POST /api/projects/{name}/agents/test` runs one minimal request with the backend, model and endpoint, outside any project, and returns a fixed outcome (works, no model, refused model, not authenticated, unavailable, usage limit, no answer) plus the model the backend reported using. It reuses `no_model` and `ENTITLEMENT_CODES`, and never returns a credential, token, settings content or CLI output.
- Desktop: each role's model is a typeable combobox of those suggestions that keeps a value not in the list, says where the list came from, and has a Test button beside it that shows the outcome and flags a model mismatch apart from success.
- Loading, empty-with-reason and error states; disabled controls say why on hover and on keyboard focus; an empty model (with no backend default) is shown as a problem at the field.
- CLAUDE.md's CI instruction points at `just ci-wait`.

Done when:

- [ ] A custom endpoint's models are fetched live, and a dead endpoint leaves the field usable with a stated reason
- [ ] Codex and Claude Code serve a shipped, versioned list with no network call, refreshed by the existing update feed
- [ ] A model outside every list still saves and runs
- [ ] The test call reports the model the backend actually used, and flags a mismatch with the configured one
- [ ] The test call reuses the existing no-model and entitlement-code classification, and never returns a secret
- [ ] The test call runs no ticket and writes nothing into a project
- [ ] The combobox is typeable, preserves an unlisted value, and shows the list's origin
- [ ] An empty model field is shown as a problem
- [ ] Loading, empty and error states render; disabled controls state why on hover and on focus
- [ ] CLAUDE.md's CI instruction points at just ci-wait
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**T82 · Pick a model from a list, and test it.** `GET /api/projects/{name}/agents/models` suggests models: live from a custom endpoint's models route (`services/agents/suggestions.py`; 3 s timeout, plain http only to localhost, successes cached 30 s, a failure an empty list with a reason), else the versioned `services/agents/catalog/models.json`, which ships as package data (added to the sidecar's `DATA`) and so is refreshed by each release through the existing update feed, with no network call. `POST /api/projects/{name}/agents/test` (`services/modelcheck`, a package of its own so it can use both `services/agents` and `run_git`) refuses an empty model before any CLI starts, returns `detect()`'s reason when the backend is logged out or unusable, else runs one turn in a throwaway git folder under the SpoolHQ home and classifies the result with `ENTITLEMENT_CODES`; it returns a fixed message plus the model the backend reported. Claude Code and the Agent SDK report it from `init`; Codex reports none, so its `model_used` is `null` and the message says so. The routes take the form's values, saved or not, checked like `project.yaml`.

Desktop: each role's model is an `Input` with a `<datalist>` of suggestions (`ModelField.tsx`), saying where the list came from (live, shipped with its version, or none with the reason), with a Test button showing the outcome, a mismatch in the warning colour apart from success. An empty model with no backend default is shown at the field; Test is then disabled and says why. The backend default hint no longer promises a CLI default. CLAUDE.md now points at `just ci-wait`.

Not done: the ticket's "custom backend with no base_url" disabled state has no counterpart, since no backend requires a base URL (decision 566). Decisions 561–567.
