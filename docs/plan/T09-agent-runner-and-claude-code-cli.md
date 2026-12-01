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

## Progress

## T09 · Agent runner and Claude Code CLI

- `services/agents/model.py`: `AgentPolicy` (`for_worktree(worktree, commands, home)`: stack commands with shell operators, wildcards or surrounding spaces refused with `PolicyError` naming the field; read-only git; exact and prefix `Bash(...)` rules; the credential deny list plus the SpoolHQ home, or the token and everything beside the worktree's path when the worktree is inside the home), `Budget`, the events (`Started`, `Message`, `ToolCall`, `FileEdit`, `Usage`, `PermissionDenied`, `RateLimit`), `Outcome`, `RunResult`, `BackendInfo`.
- `runner.py`: the `AgentRunner` protocol and `BackendUnavailableError`.
- `claude_stream.py`: the pure `ClaudeStreamParser`: usage once per message id, `FileEdit` on a successful edit inside the worktree (warning for one outside), denials from `permission_denied` messages and the result's `permission_denials` (deduplicated, each logged as a warning), rate limits, the outcome mapping (usage limits from a rejected `rate_limit_event`, an assistant `rate_limit` error or `usage limit…|<epoch>` text), micro-USD cost for API billing only, unknown events counted in `debug`; `PolicyViolation` for unrequested tools, a wrong permission mode or a message before `init`.
- `claude_cli.py`: `ClaudeCliRunner` with `detect()` (`--version` and `auth status` with a 15 s timeout and the scrubbed environment, billing from `authMethod`, subscription before `ANTHROPIC_API_KEY`, 2.1.259 minimum, Windows refused with a WSL2 hint, Linux needs `bwrap` and `socat`), `build_argv` (the documented order, `Glob`/`Grep` included, `--max-budget-usd` for API billing only), `sandbox_settings`, `child_env` (allowlist plus `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` and `DISABLE_AUTOUPDATER=1`), and `run()`: prompt on stdin, reader threads, callbacks on the calling thread, token budget, timeout, cancel, SIGINT → SIGTERM → SIGKILL to the process group (terminate/kill on Windows), teardown that always kills the group and closes the pipes, last 50 stderr lines in errors. The worktree may not overlap the user's home or a denied path.
- `fake.py`: `FakeRunner(transcript)` replays through the same parser and performs `Write` calls inside the worktree. `backends.py`: `available_runners()`.
- CLI: `spool agents` (new `cli/agents.py`) shows each backend's install, version, login (method, billing) and whether the policy is enforceable, with install/login hints; always exits 0.
- import-linter: `services.agents` may not import any other service package. New pytest marker `real_agent`.
- Docs: `docs/agents.md`, "Agents" in `docs/architecture.md`, README, `docs/testing.md` (fake runner, fake `claude`, real run), DECISIONS 88–104.
- Tests: policy validation and rules; the exact argv, budget flag, no prompt or skip-permissions flags in argv; settings JSON; environment allowlist; parser outcomes, usage per message id, cost, file edits in and outside the worktree, denials and their warning, usage limits (event, assistant error, text with and without epoch), init violations, unknown events; the adapter end to end through `fake_claude.py` (argv and stdin, scrubbed environment, callback order and thread, API billing, denial, usage limit, policy violation, the `default` mode, token budget, timeout and cancel leaving no process behind, exit without result, old version, logged out, not installed, Windows/Linux/macOS rules); the fake runner (file written, cancel, budget, violation, replay of the real recording); a guard against `--dangerously-skip-permissions`/`bypassPermissions` in `services/agents/`; `spool agents`. Fixtures in `tests/fixtures/agents/claude/`, plus `recorded/real_run.jsonl` from the real run.
- Claude Code 2.1.302's env-scrub placeholders (`.env*`, `package.json`, lockfiles, `.claude/`, `node_modules/`) are removed from the worktree after a run when new and still empty, and `detect()` probes in a throwaway temp folder (DECISIONS 104).
- Real run (`-m real_agent`, `SPOOLHQ_REAL_AGENT=1`) passed against Claude Code 2.1.302 on Linux: `hello.txt` created, the `python3` call denied, tokens reported, the worktree left with only `.git` and `hello.txt`.
- The usage-limit fixture uses epoch `1792317600`, which is `2026-10-18T10:00:00Z` (the ticket's `1792310400` is 08:00Z).
