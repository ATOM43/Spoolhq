### T14 · Local integration

Getting a finished attempt into main safely. *Depends on: T13 · 2.5 h*

- The orchestrator commits, not the agent: `T04: <title>` with a trailer linking the run.
- Rebase onto the current main, rerun the gates, squash-merge, tag `ticket/T04`.
- A rebase conflict goes back to the implementer once, with the conflict; a second conflict blocks the ticket.
- The progress entry is added to `PROGRESS.md` in the same commit.

Done when:

- [ ] Running a 3-ticket fixture project gives 3 commits on main, each with green gates
- [ ] main is never left mid-rebase, even when the daemon is killed during integration
- [ ] **M1:** the orchestrator implements and merges one real ticket in its own repo
