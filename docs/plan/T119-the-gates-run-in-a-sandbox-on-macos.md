### T119 · The gates run in a sandbox on macOS

The same rules as T118 through Seatbelt (`sandbox-exec`), so a test the agent wrote can't write outside the worktree or read credentials on a Mac either. *Depends on: T118 · 2.5 h*

- The same writable paths, denied reads, network table, settings, checks and messages as on Linux ([gates](../gates.md#sandbox)); only the wrapper differs.
- A Mac where the sandbox can't start refuses or pauses the run; it never falls back.

Done when:

- [ ] Every project command a run starts on macOS goes through `sandbox-exec`, and a test fails if one doesn't
- [ ] A test the agent wrote can't write outside the worktree, change `.git`, or read a denied file
- [ ] Lint, test and smoke have no network; install and lock have it
- [ ] The template passes install, lint, test and smoke in the sandbox on macOS
- [ ] `docs/gates.md` no longer says macOS has no gate sandbox
- [ ] Lint and tests pass, and CI is green on Linux
- [ ] `just ci-others` passes
