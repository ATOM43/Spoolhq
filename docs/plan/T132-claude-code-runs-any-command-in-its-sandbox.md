### T132 · Claude Code runs any command inside its sandbox

A list of allowed commands cost turns and left deleted files behind as empty ones, while the sandbox is what really keeps an agent in. *Depends on: T131 · 3 h*

- Git is read-only for writing roles on Claude Code and the Agent SDK: the common git folder and the worktree's `.git` can't be written, and without a known git folder no agent starts.
- After each attempt, on every backend, the worktree's `.git` is checked before SpoolHQ runs git there.
- Writing roles get the plain rule `Bash` instead of rules per command; every command stays in the sandbox. The Agent SDK's hook does the same.
- Read-only roles stay without Bash.
- More cloud logins are denied to agents and gates.
- The implementer's prompt says that it may run any command, deletes files for real, and leaves git to SpoolHQ.
- Out of scope: Codex's sandbox settings, network for agents, new writable folders.

Done when:

- [x] An implementer on Claude Code can run any command in its worktree, including deleting and moving files
- [x] It can't write outside the worktree and its temp folders, reach the network or read the denied logins
- [x] It can't change git: no commit, no branch, no moved `main`
- [x] Without a working sandbox, the run is refused
- [x] Read-only roles still can't run commands
- [x] Deleted tests, notes and acceptance cases are caught as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

**Git.** `services/git/link.py` finds the common git folder and reads the worktree's `.git` without following it; `services/runloop/gitlink.py` puts both paths in the implementer's policy, checks `.git` after each attempt and before a run goes on, and blocks the ticket when it changed. Claude Code's empty leftovers in the git folder are removed.

**A hole that was there before.** `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`, which SpoolHQ set to hide Claude Code's own credentials, makes its Linux sandbox mount `/home`, `/tmp` and `/run` writable. Commands could write in the home folder and the main repository. The variable is gone; the sandbox's own credentials list hides the three variables.

**Commands.** `AgentPolicy` has no command list any more. Writing roles get `Bash`, read-only roles don't, and the policy part is called `commands only inside the sandbox` on all backends.

**The real check** (`tests/services/agents/test_real_sandbox.py`, opt-in) passed on Linux with Claude Code 2.1.358 in one model run: seven commands worked, seven were refused, and the main repository didn't change. macOS and the Agent SDK with a real key are unchecked.

Decisions 870–873.
