### T75 · The agent can run the project's tests in its sandbox

The implementer could not run the backend suite on any attempt of any ticket in this run. *Depends on: T55 · 3 h*

- Find the blocking call. The stall is reproducible: `pytest` under the sandbox
  hangs at the fourth test in `backend/tests/test_comparisons.py`, exit 130 on
  interrupt, while the same suite passes outside the sandbox in 0.81 s and
  `vitest` passes inside it. Check in order: a write outside the worktree
  (coverage output, a temporary file), a lock on the temporary SQLite database,
  a name resolution that blackholes rather than failing fast.
- Extend T55's contract check to cover the project's `test` command as well as
  `lint`, for every backend, and to run inside the sandbox the agent will
  actually get.
- A timeout on the agent's own command execution, so a stall surfaces as a
  message rather than silence. Default from `limits.agent_command_timeout_s`.
- Refuse to start a command identical to one already running in the same
  attempt. The agent started a second concurrent `just test` while the first
  was wedged on five separate tickets.

Done when:

- [ ] The cause of the stall is identified and recorded in
      `docs/decisions/infra.md`; the backend suite runs to completion inside
      the sandbox on the dogfood repo
- [ ] The contract check fails for a backend that cannot run the project's
      `test` command
- [ ] A command that outlives the timeout returns a clear message naming the
      command and the limit
- [ ] A second identical concurrent command is refused, with its first
      invocation named
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
