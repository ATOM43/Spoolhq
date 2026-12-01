### T50 · Installers and update feed

Installers for every OS and a signed update feed, built by CI on release tags. *Depends on: T49 · 2.5 h*

- One version everywhere: the daemon package, `desktop/package.json` and `tauri.conf.json`; `just set-version <x.y.z>` updates all three, and the release fails with "Tag v0.1.0 doesn't match the app version 0.0.9" when they differ.
- `release.yml` on `v*` tags and on `workflow_dispatch` with a `dry_run` input: Linux AppImage, `.deb` and `.rpm`; the Windows NSIS setup `.exe`; a macOS `.dmg` for arm64 (x86_64 only if a GitHub runner for it exists). Each build makes the real sidecar for its OS first, then the Tauri bundle. No code signing yet; `docs/packaging.md` says how to open an unsigned app.
- Tauri's updater plugin, pinned exactly and used only from Rust (no webview permission); the public key in `tauri.conf.json`; the endpoint `https://github.com/ATOM43/Spoolhq/releases/latest/download/latest.json`.
- The workflow signs the update artifacts with `TAURI_SIGNING_PRIVATE_KEY` and its password from GitHub secrets ("Set the TAURI_SIGNING_PRIVATE_KEY secret; see docs/packaging.md" when missing) and builds `latest.json` (version, notes, date, each platform's URL and signature, an optional empty `minimum_version`). Linux updates go through the AppImage only.
- A tag creates a draft GitHub Release with every installer and `latest.json`; a dry run uploads workflow artifacts only.
- CI checks each bundle: the sidecar is inside, the T23 smoke test passes against it, and `latest.json` lists the platform with a signature.
- `docs/packaging.md`: installers, the feed, how to generate, store and back up the signing key, unsigned builds.

Done when:

- [ ] Plan.md lists the extended T50 and T52, with consistent table, totals and critical path
- [ ] A dry run produces installers for Linux, macOS and Windows, each with a working bundled daemon
- [ ] A tag produces a draft release with the installers and a signed `latest.json`
- [ ] A tag that doesn't match the app version fails the release
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
- [ ] A fresh machine with only the installer and git can create a project and run a ticket
