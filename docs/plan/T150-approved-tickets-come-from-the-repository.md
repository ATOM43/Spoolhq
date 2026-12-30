### T150 · Approved tickets come from the repository

The last part of T136, which got too big for one ticket. *Depends on: T136 · 2 h*

- With `plan: repository`, approved tickets come from `.spoolhq/tickets/` in the default branch's commit. Their files have no `status` and no `tracker_ref`; a file with one of them is invalid and says so. Drafts stay in the workspace with their status. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- Status and tracker reference of approved tickets live in `<workspace>/.spoolhq/ticket-state.json`, written atomically under the lock that ticket changes use. Without an entry a ticket is `ready`; an entry without a ticket is kept and ignored.
- An id that is both a draft and approved is an error that names both.
- `list_tickets`, `load_ticket` and `save_ticket` do this inside, so other code doesn't know where the plan is. Editing or deleting an approved ticket is refused with "Changing a plan in the repository isn't supported yet".
- `.spoolhq/` as a whole is limited to 2,000 files and 50 MB, checked before any content is read. An error of the shared file shows its own name in the app.

Done when:

- [x] A ticket of the commit runs and merges, and `.spoolhq/` in the repository is the same before and after
- [x] A damaged state file is an error that names it and never makes a finished ticket `ready`
- [x] Each refused change leaves files, commits and state as they were
- [x] Listing 100 tickets starts git at most three times, and not at all for the texts the second time
- [x] A `.spoolhq/` over a limit is refused and nothing of it is read
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Done on 2026-12-30.

- `services/tickets/store.py` puts the commit's tickets and the workspace's drafts together; `state.py` reads and writes `ticket-state.json`. The scheduler, the run loop, the tracker and the API still call `list_tickets`, `load_ticket` and `save_ticket`.
- The ETag of an approved ticket covers its file and its state. A status edit through the API also takes the lock between processes, because all approved tickets share one state file.
- A fake run with the real integrator merges a ticket of the commit; `.spoolhq/` in the repository stays the same.
- Listing 100 tickets starts git three times for a new commit and once after that, to find the commit.
- The limits of the whole folder and the file name in the app's errors, both asked for after T136.
- A project whose state or plan can't be read shows that on Home; the other projects still load.

For T137: approving has to move a draft's `tracker_ref` from its file to the state file and leave `status` out of the committed one. An agent's change to `.spoolhq/` still merges. An approval has to keep the folder within its limits, or the project stops loading.

Decisions 894–897.
