### T137 · Approving and editing commit the plan, and agents can't change it

Approved tickets reach everyone who pulls. *Depends on: T150, T156 · 4 h*

- Drafts stay in the workspace. Approval commits tickets, `CONTEXT.md`, shared settings and the UI spec in one commit. New reference images and a chosen template keep their own, before it. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- Editing an approved ticket makes one commit, also while another ticket runs. Deleting one is left out: there is no way to delete an approved ticket today.
- `.spoolhq/` is protected like the acceptance cases: an attempt that touches it is sent back.

Done when:

- [ ] An approved plan is one commit and a second clone has the same tickets
- [ ] An edit is one commit
- [ ] A dirty or moved main is refused with the reason and nothing half-written
- [ ] An agent's change to `.spoolhq/` never merges
- [ ] `just lint` and `just test` pass locally, and the work is pushed
