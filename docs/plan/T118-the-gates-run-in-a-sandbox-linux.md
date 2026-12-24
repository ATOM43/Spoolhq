### T118 · The gates run in a sandbox (Linux)

The gates run code the agent wrote with your own file access and network. On Linux every project command the run loop starts now runs under bubblewrap (decision 130 promised it). *Depends on: T79, T117 · 4 h*

- One wrapper, `services/gates/sandbox.py`, that every caller must pass: gates, the install before the first implement, lock, formatting repair, integration, acceptance, `spool gates run`. The Test button, project creation and the template check run without it, with a stated reason.
- Writable: the worktree, the project's gate cache, a private `/tmp`. Read-only: the rest, `.git` included. Hidden: credentials, browser profiles, the SpoolHQ home, `/run`.
- Network only for install and lock; the acceptance gate's `start` shares the host's.
- `gates.sandbox` settings for a gate that needs more.
- Checked before a run and before each command. A sandbox that can't start refuses or pauses the run and never falls back; no sandbox at all (macOS, Windows, turned off) is said.
- The agent keeps running lint and tests offline.
- Out of scope: macOS (T119), Windows, a sandbox setting in the app.

Done when:

- [x] Every project command of a run on Linux goes through bubblewrap, and a test fails if one doesn't
- [x] A test the agent wrote can't write outside the worktree, change `.git`, read a denied file, reach the keyring or read the daemon's environment
- [x] Lint, test and smoke have no network; install and lock have it
- [x] The template passes install, lint, test and smoke with real Chromium in the sandbox
- [x] A copy of a real managed project passes its gates in the sandbox
- [x] Without a working sandbox a run is refused or paused, never run without one
- [x] macOS and `enabled: false` say why there is no sandbox
- [x] The agent can still run lint and tests offline
- [x] The docs describe it, and decision 130 is superseded
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-24** (decisions 744–747).

- **Every command** goes through `Sandbox.wrap`, which first runs `true` with the same arguments. `SandboxError` reaches `machine.drive`, which pauses the run; `roles.problem` makes the same check before start, resume and unblock.
- **Found on the way**: when main has been merged into the branch and the sandbox breaks before the gates, resuming would have found nothing to merge and landed the branch without its gates. That merge is now undone (`git.undo_merge`).
- **Tests**: a spy sandbox counts every command of a whole run; `test_sandbox_real.py` runs hostile tests through `run_gates`. Dropping the `.git` mount, the `/run` mount or the undone merge each fails a test.
- **Template**, generated and run in the sandbox with an empty cache: install 28.8 s, lint 6.6 s, test 3.1 s, smoke with real Chromium 2.1 s, all passed. The Template smoke workflow repeats it on Linux.
- **A copy of a real managed project** (`fastapi-react`, a separate SpoolHQ home): install, format, lint and test passed; it declares no smoke command. Its lint and tests also passed offline in a sandbox like the agent's.
- **Cost**: about 6 ms per command. The first install of a project downloads everything again.
- **pnpm's store isn't shared between worktrees**: pnpm hard-links from its store, and the cache and the worktree are separate mounts, so it keeps a store in `node_modules/.pnpm-store` instead. Each new worktree downloads its packages again.
- **Known limit, not new**: a project pinning another pnpm version than the installed one still fails in the agent's sandbox, because pnpm locks in `XDG_RUNTIME_DIR` ([agents](../agents.md#the-projects-own-commands)).
