### T09 · Agent runner and Claude Code CLI

One interface for running a coding agent, with the user's own Claude Code CLI as the first backend, so a subscription is enough. *Depends on: T02 · 3 h*

- `AgentRunner.run(prompt, cwd, policy, max_turns, budget)` streams normalised events (message, tool call, file edit, usage) and returns a summary, files changed and usage.
- First adapter drives the installed `claude` CLI in headless mode with streaming JSON output, started with an argument list inside the worktree. Check the current flags in its docs.
- Policy translation: worktree-only file access and the shell allowlist (stack commands plus read-only git) are written into the CLI's own permission settings for that run. A backend that cannot enforce the policy is refused; never skip-permissions.
- Usage: subscription runs report tokens and turn a usage-limit error into a pause until the reset time; API runs report cost.
- `spool agents` lists detected backends, versions and login status. Timeout and cancel. A fake runner replays recorded transcripts for tests.

Done when:

- [ ] A real run through the `claude` CLI creates a file in a scratch repo; the same run passes in CI with the fake runner
- [ ] A command outside the allowlist is denied and logged
- [ ] A usage-limit error pauses the run with the reset time instead of failing the ticket
