### T138 · "Done" comes from the repository

Everyone who has the repository sees the same finished tickets, and none is ever built twice. *Depends on: T137 · 3 h*

- With `plan: repository`, a ticket is done when its tag or its progress note is in the default branch's history, here or on the remote as last fetched. Running, blocked and waiting stay on this machine. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- Every fetch of the default branch also brings the remote's ticket tags, into a place of SpoolHQ's own. The user's tags never change.
- A tag that couldn't be pushed is pushed again after the next merge and when SpoolHQ starts, and the project's page says so until then.
- With a remote, the repository is brought up to date before a ticket starts. One that someone else delivered meanwhile isn't started.
- A ticket whose tag is there, but whose commit isn't in the default branch any more, doesn't start and says why.

Done when:

- [x] A fresh clone shows the same done tickets, with tags or without
- [x] No finished ticket is ever started again, on any machine
- [x] A tag that isn't in main's history doesn't count, and the ticket says why it can't start
- [x] A tag that couldn't be pushed arrives later by itself and is shown until then
- [x] The user's own tags never change
- [x] Projects with their plan on the machine work as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Done on 2026-12-30. What a ticket's status says is for development only (`SPOOLHQ_DEV_REPO_PLAN=1`); pushing tags later, the check for a merge that is gone and the ids of remote tags hold for every project.

- `tickets/done.py` decides it in one place, for `list_tickets`, `load_ticket` and `ticket_source`. Listing 100 tickets starts git four times, then twice.
- The remote's ticket tags are in `refs/spoolhq/tags/`. A direct delivery now also remembers what it pushed as the remote's branch, so a checkout that couldn't follow hides nothing.
- Before a ticket starts the default branch is fetched, outside the run loop's lock (only unblocking a ticket that never started does it inside).
- Tests with several clones of a local bare repository: `tests/services/runloop/test_done_everywhere.py`.

Limits: in a shallow clone whose notes were deleted, an old tag looks like a merge that is gone. A ticket that was blocked here and then delivered by someone else keeps its worktree, and Discard refuses it because it is `done`. Until the first fetch after the update, tags that are on GitHub already are shown as missing; SpoolHQ fetches at the start when there are any.

For T139: moving a plan needs no done marks. Finished tickets are done by their tags and notes; one that has neither (merged by hand, or its notes and tag deleted) would become `ready`, so the move has to look for those first. `done` in the state file is ignored, so it can't carry them over.

Decisions 908–916.
