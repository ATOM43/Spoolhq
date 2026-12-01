### T23 · Bundled daemon

The app brings its own daemon. *Depends on: T21, T40, T36, T37, T41, T42, T43, T44, T45, T46, T47, T48, T51 · 2 h*

- The daemon is built with PyInstaller and shipped as a Tauri sidecar; the app starts it when none is running and connects to a running one otherwise.
- `devtools/` and the fake runner are left out of the build, and the packaged daemon refuses `SPOOLHQ_DEV_FAKE_RUNNER`.
- A smoke test of the built daemon (health, `spool init`) on each OS in CI.

Done when:

- [ ] The app starts the bundled daemon when none is running, and uses a running one otherwise
- [ ] The packaged daemon contains no dev tools and refuses the fake runner
- [ ] The built daemon passes its smoke test on Linux, macOS and Windows

## Progress

## T23 · Bundled daemon

- CI first: main's latest runs (T51) were green; nothing to fix.
- Build: `just build-daemon` runs `scripts/build_sidecar.py` (`pyinstaller==6.22.3` in a `build` group): one file `desktop/src-tauri/binaries/spoolhq-<triple>` with the templates and prompt files, `uvicorn`'s submodules, Copier's `jinja2_ansible_filters` (every template failed without it) and `keyring`'s metadata; `spoolhq.devtools` excluded, and the build fails if the archive listing names it. The SDK's bundled Claude Code (315 MB) stays out. Linux x86_64: 35.1 MB.
- App (`sidecar.rs`): probes `/api/health` with the token; `{"status":"ok","service":"spoolhq"}` (new `service` field, TS client regenerated) → uses it; silence → starts the sidecar with `serve` and waits up to 15 s; other answer → starts nothing. `daemon_info` carries `launch`; Home shows "Starting SpoolHQ…", "Port <n> is used by another program" (with `config.toml`/`SPOOLHQ_PORT`) or the daemon-missing panel with the log folder (`DaemonStatusPanel`, shared by Home and the project page). Exit sends SIGTERM, then kills after 5 s: SIGKILL left the one-file launcher's child serving.
- `PATH`: `core/search_path.py` appends existing `~/.local/bin`, `~/.npm-global/bin`, `~/.bun/bin`, `~/.cargo/bin`, `/opt/homebrew/bin`, `/usr/local/bin` (`%APPDATA%\npm` on Windows) and `extra_path` (new setting), never duplicated, at `spool serve` and `spool agents`; `spool agents` prints each CLI's `path`.
- CI: `package.yml` (Linux, macOS, Windows) builds and runs `scripts/smoke_sidecar.py`: `version`, the fake runner refused, `serve` + health and version with the token, `init` of an empty repo and of `fastapi-react`, `prompt show`. `rust.yml` runs `just sidecar-placeholder` first (empty file; `tauri-build` needs it).
- T51 fix: the project page and ticket drawer tests answer `GET …/tracker`.
- Live (Fedora): with no daemon, `just desktop` started the bundled one (healthy after ~6 s), Home showed "Daemon ok", and closing the window stopped both binary processes; with `spool serve` running first, the app started nothing, showed "Daemon ok", and `spool serve` kept running after the window closed.
- Tests: Rust launch cases (running SpoolHQ, nothing, other program, no health in time, exit during start, spawn error), the health check, SIGTERM stop; Python `PATH` folders (existing only, no duplicates, `extra_path` last, Windows `APPDATA`, config), `spool agents` paths and added folders, the build script's arguments, devtools listing check and names; Vitest status derivation, the starting, port and log-folder panels.
- Docs: `packaging.md` (new), `architecture.md`, `testing.md`, `docs/README.md`; DECISIONS 450–456.
