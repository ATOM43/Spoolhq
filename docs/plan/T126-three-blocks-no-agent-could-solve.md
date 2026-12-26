### T126 · Three blocks no agent could solve

Three tickets of real unattended runs blocked although nothing was wrong with the work. *Depends on: T97, T120 · 4 h*

- A dependency on another package, crate or workspace member of the same repository needs no version and no approval; everything from outside is checked as before.
- A manifest problem that stops the install before the implementer goes to the agent, with the user's note, instead of ending the attempt.
- An attempt in which no agent started uses no retry, is never compared by the no-progress stop, and is shown as what it is.
- A ticket whose own scope replaces a recorded decision can merge: the reviewer names the decision, code checks it, and SpoolHQ marks it as superseded in the merge commit.
- The reviewer and the resolver know which files the implementer can never change.

Done when:

- [x] A dependency on another part of the same repository needs no version and no approval
- [x] Everything from outside the repository is checked as strictly as before
- [x] A problem in a manifest found before the agent starts reaches the agent, with the user's note
- [x] An attempt without an agent uses no retry and never counts as "no progress"
- [x] A ticket whose scope replaces a decision can merge, and SpoolHQ marks the decision
- [x] No reviewer or resolver is told to ask for a change the implementer may never make
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Local dependencies: `local_folder` in `services/runloop/dependencies.py` decides, on git's list of the repository's files (`Tree`). Locking, approvals, the merge policy and the setup ticket all use it. A change also counts when only the place changes, so a name let in as local can't come from a registry unseen (825, 826). The texts for people moved from `locking.py` to `lock_text.py`, which names the manifest and the form for its kind.
- Before the agent: `manifest_problem` in `locking.py` looks at the manifests the branch changes; unreadable, in conflict or unpinned means `ctx.not_installed`, and the prompt starts with "Fix this first". A failing lock command, or none, blocks at once (827).
- `Attempt.agent_started` reads the prompt's hash, written right before the runner starts. Retries, the round and the no-progress check skip attempts without it, and notes stay unread until an agent got them (828). `never_started` is in the API, the CLI and the app.
- Decisions: `replaces_decision` in the reviewer's answer, checked in `review/verdict.py` against the decisions at the merge base (829); `notes/supersede.py` marks entry and index in the squash commit (830). `off_limits` in `runloop/guards.py` tells the reviewer and the resolver what the implementer can never change (831).
- Known: a wrong version that an earlier agent left, and that only the lock command refuses, blocks the ticket when it fails before the next agent; the reason names the worktree to fix it in.
- No run with a real model.
