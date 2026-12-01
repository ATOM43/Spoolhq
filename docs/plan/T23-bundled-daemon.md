### T23 · Bundled daemon

The app brings its own daemon. *Depends on: T21, T40, T36, T37, T41, T42, T43, T44, T45, T46, T47, T48, T51 · 2 h*

- The daemon is built with PyInstaller and shipped as a Tauri sidecar; the app starts it when none is running and connects to a running one otherwise.
- `devtools/` and the fake runner are left out of the build, and the packaged daemon refuses `SPOOLHQ_DEV_FAKE_RUNNER`.
- A smoke test of the built daemon (health, `spool init`) on each OS in CI.

Done when:

- [ ] The app starts the bundled daemon when none is running, and uses a running one otherwise
- [ ] The packaged daemon contains no dev tools and refuses the fake runner
- [ ] The built daemon passes its smoke test on Linux, macOS and Windows
