### T13 · Run loop [Done]

The state machine that ties T08 to T12 together. *Depends on: T06, T07, T08, T10, T11, T12 · 3.5 h*

- Worktree → implementer → gates → retry with the errors (up to 3) → reviewer → fix with the review notes (up to 2) → integrate.
- Limits used up, or a needs\_human verdict: the ticket is blocked and its worktree kept for inspection.
- One run at a time per project, enforced by a lock; pause, resume and cancel.
- `orch run next` and `orch run all`, which stops at the first blocked ticket.

Done when:

- [ ] Fake-runner tests for the happy path, a gate retry, a review retry and the blocked path
- [ ] Cancel during a run removes the worktree and puts the ticket back to ready
