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

## Progress

## T50 · Installers and update feed

- Plan (own commit): T50 is now Installers and update feed (2.5 h); new T52 · Update check in the app (Phase 4, 1.5 h, depends on T50); T26 depends on T52 too; 51 tickets, 112.5 h; critical path … → T49 → T50 → T52 → T26 (48.5 h).
- CI first: main's latest runs (T49) were green; nothing to fix.
- Inventory (2026-11-23): `tauri.conf.json` had `bundle.active: false`, no targets, no updater; `@tauri-apps/cli` 2.12.3 bundles deb, rpm, appimage (Linux), nsis, msi (Windows), app, dmg (macOS); `createUpdaterArtifacts` signs the AppImage, the NSIS setup and `.app.tar.gz` with `TAURI_SIGNING_PRIVATE_KEY` (a `.sig` each, the trusted comment carrying the version), refuses to sign without a matching `pubkey`, and writes no `latest.json`; `tauri-plugin-updater` 2.14.1 is the newest 2.x; GitHub runners: `macos-26`/`macos-latest` (arm64) and `macos-26-intel` (x86_64).
- Versions: `scripts/release.py` `set-version`, `check-tag` ("Tag v0.1.0 doesn't match the app version 0.0.9", differing files, empty public key); `just set-version <x.y.z>` writes the daemon's `pyproject.toml`, `desktop/package.json` and `tauri.conf.json`, then `uv lock`.
- `release.yml` (`v*` tags, `workflow_dispatch` with `dry_run` and a dry-run-only `pubkey`): checks the signing secrets ("Set the TAURI_SIGNING_PRIVATE_KEY secret; see docs/packaging.md") and the tag; per OS builds the real sidecar, then `tauri build --bundles …`; collects the installers and `latest-<platform>.json`; checks the sidecar inside each bundle and smoke-tests it (extracted AppImage, mounted `.dmg`, silent NSIS install); a last job merges `latest.json` (version, notes from the tag message, date, `minimum_version: ""`, each platform's URL and signature, key ids checked against the public key) and creates a draft release, or uploads artifacts for a dry run.
- App: `tauri-plugin-updater` =2.14.1 registered in Rust, no webview permission; `plugins.updater` with the GitHub `latest/download/latest.json` endpoint, `requireSignedVersion`, and an empty `pubkey` for the user to fill; macOS ad-hoc signed (`signingIdentity: "-"`).
- Local (Fedora 44, throwaway key in a temp folder): AppImage 146.8 MiB, `.deb` and `.rpm` 40.1 MiB; the sidecar inside the extracted AppImage passed the smoke test; `collect` and `check-feed` passed on the signed AppImage.
- Tests: `tests/test_layout.py` (set-version on all three files, non-semver, mismatched tag message, differing versions, public key needed, the feed's platforms, URLs and signatures, a missing signature, macOS renaming, a missing installer, merge, signature key ids).
- Docs: `packaging.md` (installers, the feed, the signing key, unsigned builds), `architecture.md` (CI); DECISIONS 463–468.
