### T49 · Background running and tray

Runs keep going when the window closes. *Depends on: T23 · 1.5 h*

- Closing the window leaves the daemon and any run going.
- A tray icon with Open and Quit.
- Quit stops the daemon and any running agent cleanly, with the run marked as cancelled, not interrupted.

Done when:

- [ ] Closing the window leaves a run going, and reopening shows it live
- [ ] Quitting from the tray stops the daemon and any running agent cleanly, with no leftover process

## Progress

## T49 · Background running and tray

- CI first: main's latest runs (T23 smoke-test fix) were all green; nothing to fix.
- Inventory: the app started the sidecar with `std::process` and, on `RunEvent::Exit`, sent SIGTERM via `kill -TERM <pid>` then a kill after 5 s (a plain kill on Windows, leaving the launcher's child); only `WindowEvent::Destroyed` was handled; no tray. Tauri 2.12: tray behind the `tray-icon` feature (`TrayIconBuilder`, `tray-icon` 0.25.1 already locked), `WindowEvent::CloseRequested { api }` with `prevent_close`, `RunEvent::ExitRequested { code: None }` for user quits (Cmd+Q), `RunEvent::Reopen` on macOS; left clicks aren't reported on Linux.
- Daemon: `[desktop] keep_running` (default true) in `config.toml` (`Settings.desktop`), shown in `GET /api/settings` and saved by `PUT /api/settings/desktop` through `core/config_file.py` `set_bool` (line edit, other lines kept, refuses inline tables and dotted keys with 409 `config_not_saved`); `POST /api/shutdown` (`api/routers/shutdown.py`, `services/runloop/shutdown.py` `cancel_all`) cancels every active run like Cancel and stops uvicorn with exit 0 (`_Server.request_exit`).
- Rust: `process.rs` (process group on Unix, signals to the group with `kill -- -<pgid>`; Job Object with kill-on-close on Windows via `windows-sys` =0.61.2), `quit.rs` (close/hide decision, `keep_running` read, reopen, quit plan and confirm text, tray status line, `shut_down`: ask, wait 15 s, kill group/job), `tray.rs` (tray menu with status, Open SpoolHQ, Quit; 3 s status poll; native confirm; `app_quit`); `tauri-plugin-single-instance` =2.5.5 shows the window on a second launch; `tauri` gains the `tray-icon` feature.
- Desktop: Settings → General has **Keep running when the window is closed** and **Quit SpoolHQ** (for desktops without a tray). New capability: `allow-app-quit` only.
- `just install` also runs `sidecar-placeholder`.
- Live (Fedora 44, GNOME without AppIndicator, so no tray; the built debug app under XWayland, a stand-in launcher `uv run … spool serve` with the blocked fake scenario, since the packaged binary refuses the fake runner): closing mid-run hid the window, the app and run went on; starting the app again exited at once and showed the window; with Keep running off, closing during T02's run showed "A run is going (T02). Quit stops it; the ticket goes back to Ready." and closing that dialog kept everything running; closing while idle shut the daemon down without asking; during T03's run, Return on the confirm quit: run 3 `cancelled` ("cancelled by the user"), worktree gone, T03 ready, no SpoolHQ process left. With the real one-file binary: launcher and daemon in one process group, idle quit left no process. An external `spool serve` kept answering after the app quit.
- Tests: shutdown with a run (cancelled, worktree removed, exit requested), idle, 401; `spool serve` exits 0 on shutdown; keep_running save, validation and the uneditable file; `set_bool` cases; Rust: close hides/quits, keep_running read, second launch reopens, quit plan texts, status lines, shutdown then kill after the timeout, refused request falls back to SIGTERM, external daemon never asked; a launcher-with-child test per OS (process group on Linux/macOS, Job Object on Windows); Vitest for the toggle, its error and Quit SpoolHQ.
- Docs: `packaging.md` (closing, tray, quitting, GNOME, process group and Job Object), `api.md` (shutdown, desktop settings), `architecture.md`; DECISIONS 457–462 (458 replaces 455).
