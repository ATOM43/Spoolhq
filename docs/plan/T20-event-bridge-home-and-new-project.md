### T20 · Event bridge, Home and New project

Live events in the app, the project list and project creation. *Depends on: T03, T19 · 2 h*

- Event stream through Rust: commands that open the daemon WebSocket, authenticate and forward each event to the webview over a Tauri channel, reconnecting with `since`; the token never enters the webview.
- Query hooks for projects, tickets, runs and agents; run events update them, no polling while the stream is up.
- Home: project list with progress and status, a "Needs you" section, and an empty state that opens New project.
- New project dialog: name, repo path or template, the three stack commands with **Test**.
- A daemon-not-running state on Home instead of a blank window, which recovers by itself.

Done when:

- [ ] Run events reach the app through Rust; the token never enters the webview
- [ ] From Home, create a project from a repo path or template, with each stack command tested, without touching the CLI
- [ ] Home shows empty, loading, error and daemon-missing states

## Progress

## T20 · Event bridge, Home and New project

- Step 0: `Plan.md` splits T20 into T20 (this ticket, 2 h) and T32 (Settings, project panel and Spec tab, 2 h); T21 and T22 depend on T32. 31 tickets, 77 h, critical path 28.5 h.
- Events through Rust: `events_subscribe` / `events_unsubscribe` hold the daemon WebSocket (auth first, `since` reconnects with 0.5 s → 10 s backoff, final on 4401/4404/1008) and forward envelopes over a Tauri channel; `subscribeEvents` keeps its name on top of them, without `getToken()`. CSP unchanged. New: `tokio-tungstenite` 0.30.0.
- Query hooks in `entities/project`, `ticket`, `run`, `agent`; run events invalidate the project, ticket and run queries (coalesced, no polling).
- Home: project list with a progress line and status as icon + label, "Needs you" (blocked, awaiting approval, paused runs), empty, loading, error and daemon-missing states; recovers by itself when the daemon is back.
- New project dialog: name, repo (Tauri folder picker) or template from `GET /api/templates`; then the install, lint and test commands, each with **Test** (`POST …/commands/test`, gates code, no shell, 90 s), saved with the settings ETag. API field errors show next to their fields. New: `tauri-plugin-dialog` / `@tauri-apps/plugin-dialog` 2.8.3.
- Tests: Rust (auth first, `since` after 4408 and after a drop, unsubscribe closes with 1000, 4401 stops), Vitest (Home in every state, "Needs you" once per kind, a run event updates progress with one refetch, New project field errors, Test pass/fail/timeout, created project appears, daemon down → back), daemon (command test pass, fail, timeout, missing program, shell syntax refused and never run, cwd is the repo, no token → 401; template list).
- Docs: `architecture.md` (data and live events), `api.md`, `desktop/README.md`; DECISIONS 306–312.
