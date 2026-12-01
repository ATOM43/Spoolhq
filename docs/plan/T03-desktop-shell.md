### T03 · Desktop shell

A Tauri window that reaches the daemon. *Depends on: T02 · 2.5 h*

- Tauri 2, React, Vite, TypeScript, Tailwind, shadcn/ui, TanStack Query.
- In development the app connects to a running daemon; bundling it comes in T23.
- Empty routes: Projects, Project board, Run, Settings.
- A typed fetch helper that turns non-2xx responses and a missing daemon into readable errors.

Done when:

- [ ] The window shows "Daemon: ok"
- [ ] With the daemon stopped, the app says how to start it instead of showing a blank window
