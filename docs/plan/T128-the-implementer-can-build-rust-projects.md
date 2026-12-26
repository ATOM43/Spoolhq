### T128 · The implementer can build and test Rust projects

In a real unattended Rust run, tickets blocked on compile errors that any build would have shown: the agent's cargo didn't know where the installed crates were. *Depends on: T118, T126 · 2 h*

- The implementer gets the gates' `CARGO_HOME`, read-only, when the gates' sandbox is on, and always `CARGO_NET_OFFLINE=true`; a crates.io login there or in `~/.cargo` is denied to the agent and the gates.
- A `Cargo.lock` that changed while the agent worked is put back in SpoolHQ's own commit and the attempt goes on. Every other lockfile, and an added or deleted `Cargo.lock`, is refused as before.
- An attempt whose agent could never run lint or test, because its packages weren't available offline, gets a warning in the Run tab and `spool runs show`.
- Out of scope: gates and their verdicts, other tools' folders, network for the agent.

Done when:

- [x] In a Rust project, the implementer can run lint and test offline with the project's crates
- [x] It can't write to the crates folder or read a crates.io login
- [x] A `Cargo.lock` that cargo rewrote doesn't cost an attempt, and nothing from it stays
- [x] An attempt whose agent couldn't run the checks says so
- [x] Python and Node projects behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- The folders: `AgentPolicy.tool_homes` replaces `pnpm_home` and is filled by `with_tools`, which also denies the login files in them; `Bubblewrap.tool_homes` names the folders (836, 837).
- `target`: SpoolHQ's allowlist passes no `CARGO_*` variable, so nothing of SpoolHQ's moves it out of the worktree. A `target-dir` in a cargo config still would, for the gates too.
- The lockfile: `runloop/cargo_lock.py` runs right after the attempt's commit, before any check that could end the attempt (838).
- The warning: `runloop/offline.py`; the matching line is stored with the command's result in the run log (839).
- Real check: Codex with `gpt-6.2-sol` ran `just test` (`cargo test` with one registry crate) in its own sandbox and reported exit code 0, in one model run. A test with a real cargo under bubblewrap covers the same without a model.
- Known: a manifest change that is no dependency change, such as a new package version, doesn't start the lock command, so `Cargo.lock` stays as it was. A setup ticket whose `cargo test` creates a first `Cargo.lock` is still sent back.
