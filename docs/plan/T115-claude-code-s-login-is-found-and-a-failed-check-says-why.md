### T115 · Claude Code's login is found, and a failed check says why

Claude Code worked in the terminal but SpoolHQ showed it as not logged in: a login held only in `CLAUDE_CODE_OAUTH_TOKEN` was dropped by the environment allowlist, and every failed check read as "not logged in". *Depends on: T79 · 2.5 h*

- A failed or unreadable login check says so, with its reason. An expired login has its own message. The same for Codex.
- Claude Code's login is found in all three documented places: the saved login, `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, in that order. An empty variable counts as not set.
- The token goes only into the `claude` process's environment, never with a custom `base_url`.
- Settings and `spool agents` show which login was found; with none, all three ways to log in.

Done when:

- [x] The cause on this machine is named, with evidence and no secrets
- [x] SpoolHQ finds the login
- [x] A check that failed is never shown as "not logged in"
- [x] A login in `CLAUDE_CODE_OAUTH_TOKEN` works, and the agent's commands can't see the token
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- Cause: the only login on the machine is in `CLAUDE_CODE_OAUTH_TOKEN`; there is no saved one. The daemon had the variable and `child_env` dropped it. Adding that one variable to SpoolHQ's child environment changed `claude auth status` from exit 1, `loggedIn: false` to exit 0, `authMethod: oauth_token`. The scrub variable, `PATH`, the config folder and the working folder changed nothing.
- `services/agents/login.py` (new) holds the probe both CLI adapters share, the failure texts and the cleaning of quoted output.
- Claude Code 2.1.358 still says `loggedIn: true` with exit 0 for an expired login; only `loginExpiresAt` shows it. Its bubblewrap message goes to stderr, which the probe used to drop.
- Real check: in a run through the adapter, the agent's command saw `CLAUDE_CODE_OAUTH_TOKEN` set but empty, and so did the two processes it could inspect. Claude Code removed the token; the command's shell then loaded the user's `~/.bashrc`, whose `secret-tool` call can't reach the keyring in the sandbox. The ticket's stop rule said "must not be set"; the user decided that empty counts as not set.
- SpoolHQ's git calls no longer inherit the token either.
- Tests: `tests/services/agents/test_login.py`. Without the new failure messages 10 fail, without the token login 3.
- Decisions 741 and 742.
