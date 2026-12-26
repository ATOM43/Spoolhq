### T127 · "No progress" compares what failed, and Rust tests are recognised

A ticket of a real unattended Rust run blocked with "no progress" although each attempt had fixed a test. *Depends on: T71, T126 · 2.5 h*

- `failing_tests` finds the failing tests of `cargo test` and `cargo nextest`, and all a failed Rust test printed is one diagnostic.
- "No progress" needs the same fingerprint and the same `detail`: a hash of the failing tests and diagnostics of every failing gate, without what changes by itself.
- The block's reason names the first failing tests; the retry prompt says which are fixed, new and still failing.
- Out of scope: the retry limits, the gates themselves, the resolver's once-per-fingerprint rule and failures without gate output.

Done when:

- [x] A retry that fails on another test, or with another message, is not "no progress"
- [x] A retry that fails identically still stops the ticket, and the reason names the tests
- [x] Failing Rust tests are listed for the agent, with their panic messages kept in long output
- [x] Python and TypeScript projects list their failing tests as before
- [x] The retry limits still end every ticket
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Rust: `gates/rust_tests.py` reads cargo's `failures:` lists with the source of each binary, and nextest's `FAIL` lines; `gates/output.py` uses it for the names and the diagnostics (834). Checked against the output of a real `cargo test` with doc-tests, `should_panic`, `-q`, `--show-output` and `--nocapture`; nextest isn't installed here, so its format is the one the ticket gives.
- The same failure: `gates/detail.py` normalises and hashes, the gate runner stores each gate's hash in `GateResult.detail` from the full output, and `Failure.same_as` compares fingerprint and `detail` (832, 833).
- Messages: `runloop/failing.py` reads the names back from `gates.json`, where secrets are redacted, for the reason and for `failing_changes` in the retry prompt (835). In the app only the reason's line wraps long names.
- Known: two test binaries with the same source path and name in one workspace (two crates with `tests/cli.rs`) give the same test names. Their diagnostics still count one by one.
- No run with a real model.
