### T32 · Settings, project panel and Spec tab

The setup dialog and the panel where a project is written and planned. *Depends on: T20 · 2 h*

- Settings dialog: detected backends with version and login status; write-only secrets (Anthropic key, GitHub and ClickUp tokens) in the keychain; opens on first run when no backend is ready.
- Project panel shell: header with progress line and run controls that change with state (disabled controls say why); tabs Spec, Tickets, Run.
- Spec tab: markdown editor with autosave via ETag/If-Match, a conflict dialog on 412, and **Generate plan**.

Done when:

- [ ] From a fresh install: set the key, create a project, write a spec and generate a plan without touching the CLI
- [ ] Every disabled control shows why and what to do
