### T52 · Update check in the app

Tell users about a new version and install it safely. *Depends on: T50 · 1.5 h*

- Check the update feed at launch and every 6 h, from Rust.
- "Update available · v0.2.0" in Home's top bar and Settings → About, with the release notes as plain text.
- **Install and restart**, disabled with a reason while a run is going.
- A setting to turn checks off; a failed check shows only a quiet line in About.
- The feed's `minimum_version` field is read but not enforced in v0.1.0.

Done when:

- [ ] A newer version in the feed shows the notice, and Install and restart updates the app
- [ ] An update never installs while a run is going
- [ ] An update with a bad signature is refused

## Progress

## T52 · Update check in the app

- CI first: main's latest runs (T50 fixes) were green; nothing to fix. The release public key (`~/.tauri/spoolhq.key.pub`) is in `plugins.updater.pubkey`; both signing secrets exist.
- Rust: `update.rs` (status, `check`, `install` order behind `InstallSteps`, `dev_feed`, `install_kind`) and `update_app.rs` (state, launch + 6 h timer started after the daemon is up, `update_status` and `update_install` commands, the real steps); `quit::read_desktop_flag` reads `keep_running` and `check_updates`; the capability gains only the two commands' permissions.
- Daemon: `desktop.check_updates` (default true) in `DesktopSettings`; `PUT /api/settings/desktop` writes only the keys sent. TS client regenerated.
- Desktop: `entities/update` (status read every 60 s, Check now, install); Home's top-bar `UpdateNotice`; Settings → About's `UpdateSection` (up to date, quiet failure, off, available with notes as plain text, Install and restart with the run reason, the external-daemon line, the package notice); Settings → General's Check for updates.
- Release: Linux builds on `ubuntu-22.04` (the oldest offered); `scripts/check_glibc.py` fails above 2.35 (AppImage and the sidecar's bundled libraries; a local Fedora build of the sidecar already reads 2.35); `release.py check-tag` refuses a tag that isn't annotated with a message.
- Tests: Rust (newer → available with notes and `minimum_version`, same → up to date, malformed feed and closed port → quiet failure, checks off → no request, install order with an app-started or external daemon, refused during a run or without an answer, a package signed by another key refused with nothing installed and the trusted key accepted, a failed install restarting the daemon, the dev feed ignored in release builds and anything but `http://127.0.0.1`, AppImage vs package); pytest (`check_updates` saved alone, glibc 2.31 passes and 2.39 fails, a lightweight or empty tag fails with the fixed text); Vitest (the top-bar notice, About's states, notes as inert text, the disabled reason during a run, no install button for packages, the General toggle re-checking).
- Launch crash from T50 fixed: the updater's `rustls-no-provider` reached the app's own reqwest client, which panicked at launch; the ring provider is installed first (regression test).
- Docs: `packaging.md` (Updating the app, supported Linux versions, the glibc check, annotated tags); DECISIONS 469–476.
