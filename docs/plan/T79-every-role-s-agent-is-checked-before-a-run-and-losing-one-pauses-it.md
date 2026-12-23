### T79 · Every role's agent is checked before a run, and losing one pauses it

A run starts only when the planner, implementer and reviewer can all run, and a backend that goes away during a run pauses it instead of blocking the ticket. *Depends on: T27, T30, T84, T91 · 3 h*

This replaces the old scope, "Codex is the only supported backend", which is dropped: Claude Code, Codex and the Claude Agent SDK all stay supported.

- One check per role, `role_problem`: its endpoint resolves, it has a model, and its backend is installed, logged in and enforces that role's policy. It starts no agent, makes no model request and never falls back.
- Starting, resuming, unblocking and rejecting check all three roles first, and a refusal changes nothing. Approving doesn't check. Fixed agents (tests, the dev fake runner) aren't checked.
- Planning, ticket drafting and `spool plan generate` check the planner only.
- A `BackendUnavailableError` during an attempt pauses the run, decided by type: attempt `interrupted`, no retry used, the worktree kept, no resume time.
- `run all` checks again before each next ticket and leaves it `ready` when a role can't run. A refused scheduled resume shows on the run.
- `spool agents --project` shows each role as ready or with its problem.
- Out of scope: whether the account may use a model or has quota left, which only a real request shows; the resolver's own failure handling; desktop changes.

Done when:

- [x] A run doesn't start, resume or get unblocked while any role can't run, and the message names the role and the fix
- [x] A refusal changes no run, ticket or worktree
- [x] Planning needs only the planner
- [x] A backend lost during a run pauses it, uses no retry and keeps the work
- [x] An unattended run never blocks a ticket because a backend is unavailable
- [x] `spool agents --project` shows whether each role is ready
- [x] Claude Code, Codex and the Agent SDK all stay supported
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- `services/endpoints/resolve.py`: `role_problem` and `first_problem` replace `role_refusal` and `first_refusal`. A backend that reports policy parts is judged on the role's own, with the adapters' own `refusal`. Roles that share a backend and endpoint are detected once. For Codex it also refuses a `worktrees_dir` under a temp folder, as `run` does.
- `services/runloop/roles.py` (new) holds the loop's side: `check`, `stops_before`, `auto_resume`, and `resumable`, moved out of `loop.py`. `over_budget` moved from `machine.py` to `retries.py`. Both files are under 500 lines.
- `agent_lost` in `machine.py` is the pause. The attempt that was cut off is repeated on resume, the existing path: after a lost reviewer the implementer runs again on its committed work, since the loop can't resume at the review alone.
- Changes requested on a pull request go through the same check; the poller tries again at its next poll.
- `spool plan generate` gets a runner that only refuses, so `spool plan approve` still approves and reports each ticket's failed cases.
- Not covered: losing the planner while a ticket's acceptance cases are written, before its first attempt, still leaves the ticket in `awaiting_approval`, as before.
- Tests: `tests/services/runloop/test_roles.py`, the `role_problem` table in `test_resolve.py`, the two CLI commands. Without the start check 3 tests fail, without the pause 5. No real CLI or model was run.
- Decisions 735–737.
