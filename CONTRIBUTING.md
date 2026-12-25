# Contributing to SpoolHQ

Thanks for helping. SpoolHQ is pre-alpha, so expect things to move.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you if needed)
- [Node.js](https://nodejs.org/) 24 LTS
- [pnpm](https://pnpm.io/) — the exact version is pinned in `desktop/package.json` (`packageManager`)
- [just](https://just.systems/)
- [Rust](https://rustup.rs/) via rustup — the toolchain is pinned in `rust-toolchain.toml`
- Tauri's system packages for your platform — see [Run the desktop app](README.md#run-the-desktop-app)
- git

Linux, macOS and Windows are all supported. On Windows, `just` runs recipes in PowerShell.

## Commands

| Command | What it does |
| --- | --- |
| `just install` | Installs Python and Node dependencies exactly as locked |
| `just lint` | ruff, ruff format check, mypy, import-linter, the 500-line limit on source files (`scripts/check_line_limit.py`), ESLint (including the Feature-Sliced Design boundaries), Prettier check, `tsc --noEmit`, `cargo fmt --check`, `cargo clippy -- -D warnings` |
| `just test` | pytest and Vitest with coverage (daemon floor 85%), and `cargo test` — see [docs/testing.md](docs/testing.md) |
| `just dev` | Starts the daemon (`spool serve`) and the desktop app (`pnpm tauri dev`) |
| `just daemon` / `just desktop` | Starts only one of them |
| `just ci-last` | At the start of a session: prints how the last finished push run of each workflow on `main` ended, with its commit and failed jobs, and the last "Other systems" run. Never waits. Exit code 0 if green, 1 if red, 2 if it can't be read |
| `just ci-wait` | Only when you want to wait for CI: waits for this commit's push runs, prints each run's and job's conclusion, exits non-zero if any failed. Then one line on the last finished "Other systems" run, which never changes the exit code. Use it; don't write your own watcher |
| `just ci-others` | Starts the "Other systems" workflow (macOS and Windows) on the pushed `main`, waits for that run and prints each job's conclusion |

Run `just lint && just test` before you push.

## Workflow

- Work is planned as tickets with IDs like `T07`.
- **Work on `main`.** No branches and no pull requests: commit each finished ticket to `main` and push.
- Keep each commit inside its ticket's scope, and check the ticket's "Done when" list before you push.
- **A ticket is done when `just lint` and `just test` pass locally and it is pushed**; nobody waits for CI. Each session starts with `just ci-last`: if it is red, fix that first with its own commit on `main`. Re-running a failed job until it is green is a retry, not a fix.
- **macOS and Windows run every night** (the "Other systems" workflow), not on every push. Code still has to support all three systems: only the time of the check changes. Run `just ci-others` only when a person asks for it. A red nightly run is fixed with its own commit on `main`, not inside another ticket; if `ci-last` shows one, name it in your report.
- Never force-push `main`.
- Code goes where [docs/architecture.md](docs/architecture.md) says; `just lint` enforces the layer rules.
- No source file over 500 lines (tests are exempt); split it along its responsibilities. An exception goes in `ALLOWED` in `scripts/check_line_limit.py`, with the reason.
- Commit in small, logical steps with clear messages.
- Never commit secrets, tokens or machine-specific paths.

## Licence

By contributing you agree that your contributions are licensed under the [Apache-2.0 licence](LICENSE).
