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
