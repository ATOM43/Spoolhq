### T138 · "Done" comes from git tags

A clone shows which tickets are done without status commits. *Depends on: T137 · 3 h*

- A ticket is done when its tag is in the default branch's history. Running, blocked and waiting are local. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- With a remote, the tag is pushed with the merge. A tag that couldn't be pushed is pushed again with the next merge and at the start of SpoolHQ, and shown until then.
- When tags are missing, tickets that were merged are not offered to run again.

Done when:

- [ ] A fresh clone shows the same done tickets
- [ ] Without tags it says so and starts nothing twice
- [ ] A tag on another branch doesn't count
- [ ] `just lint` and `just test` pass locally, and the work is pushed
