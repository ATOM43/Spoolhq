### T27 · Agent roles, custom endpoints and contract suite

The shared parts every backend needs. Numbered T27 so existing IDs stay fixed. *Depends on: T09, T14 · 2 h*

- `project.yaml` picks a backend per role (planner, implementer, reviewer), with `agents.default` as the fallback.
- Each backend takes an optional `base_url` and `model`, so a local model server (for example Ollama) can be used later without code changes. Plain http only for localhost.
- One contract test suite every adapter must pass: recorded transcripts in CI, installed CLIs locally.
- `spool agents --project <name>` shows which backend each role uses.

Done when:

- [ ] Planner, implementer and reviewer can each use a different backend
- [ ] Each backend accepts a custom `base_url` and `model`
- [ ] The contract suite passes for every adapter
