### T150 · Approved tickets come from the repository

The last part of T136, which got too big for one ticket. *Depends on: T136 · 2 h*

- With `plan: repository`, approved tickets come from `.spoolhq/tickets/` in the default branch's commit. Their files have no `status` and no `tracker_ref`; a file with one of them is invalid and says so. Drafts stay in the workspace with their status. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- Status and tracker reference of approved tickets live in `<workspace>/.spoolhq/ticket-state.json`, written atomically under the lock that ticket changes use. Without an entry a ticket is `ready`; an entry without a ticket is kept and ignored.
- An id that is both a draft and approved is an error that names both.
- `list_tickets`, `load_ticket` and `save_ticket` do this inside, so other code doesn't know where the plan is. Editing or deleting an approved ticket is refused with "Changing a plan in the repository isn't supported yet".

Done when:

- [ ] A ticket of the commit runs and merges, and `.spoolhq/` in the repository is the same before and after
- [ ] A damaged state file is an error that names it and never makes a finished ticket `ready`
- [ ] Each refused change leaves files, commits and state as they were
- [ ] Listing 100 tickets starts git at most three times, and not at all for the texts the second time
- [ ] `just lint` and `just test` pass locally, and the work is pushed
