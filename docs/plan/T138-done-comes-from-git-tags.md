### T138 · "Done" comes from the repository

Everyone who has the repository sees the same finished tickets, and none is ever built twice. *Depends on: T137 · 3 h*

- With `plan: repository`, a ticket is done when its tag or its progress note is in the default branch's history, here or on the remote as last fetched. Running, blocked and waiting stay on this machine. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- Every fetch of the default branch also brings the remote's ticket tags, into a place of SpoolHQ's own. The user's tags never change.
- A tag that couldn't be pushed is pushed again after the next merge and when SpoolHQ starts, and the project's page says so until then.
- With a remote, the repository is brought up to date before a ticket starts. One that someone else delivered meanwhile isn't started.
- A ticket whose tag is there, but whose commit isn't in the default branch any more, doesn't start and says why.

Done when:

- [ ] A fresh clone shows the same done tickets, with tags or without
- [ ] No finished ticket is ever started again, on any machine
- [ ] A tag that isn't in main's history doesn't count, and the ticket says why it can't start
- [ ] A tag that couldn't be pushed arrives later by itself and is shown until then
- [ ] The user's own tags never change
- [ ] Projects with their plan on the machine work as before
- [ ] `just lint` and `just test` pass locally, and the work is pushed
