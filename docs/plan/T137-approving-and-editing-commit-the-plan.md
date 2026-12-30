### T137 · Approving and editing commit the plan, and agents can't change it

Approved tickets reach everyone who pulls. *Depends on: T150, T156 · 4 h*

- Drafts stay in the workspace. Approval commits tickets, `CONTEXT.md`, shared settings and the UI spec in one commit. New reference images and a chosen template keep their own, before it. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- Editing an approved ticket makes one commit, also while another ticket runs. Deleting one is left out: there is no way to delete an approved ticket today.
- `.spoolhq/` is protected like the acceptance cases: an attempt that touches it is sent back.

Done when:

- [x] An approved plan is one commit and a second clone has the same tickets
- [x] An edit is one commit
- [x] A dirty or moved main is refused with the reason and nothing half-written
- [x] An agent's change to `.spoolhq/` never merges
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Done on 2026-12-30, in development only (`SPOOLHQ_DEV_REPO_PLAN=1`). At about 1,000 added source lines it is over the planned 800; editing was already written by then, so it wasn't split off.

- Every change to `.spoolhq/` goes through `change_plan`: one commit, read back before the branch moves, pushed first with `git.remote`, refused with the file's name when someone else changed that file. Same content is no commit.
- Approving commits tickets, spec, UI spec, the stack's shared settings, `TEMPLATE.md` and `setup.json` together. Images and a template come before, each on their own. Tests copy every folder at each step, as a killed process would leave them, and approve again: same result, no commit twice.
- Editing a ticket, the spec or shared settings is one commit, without and with a remote. Shared settings go before local ones, and a failure saves neither.
- `TEMPLATE.md` and `setup.json` come from the commit, so a second clone plans and runs the same way.
- No agent's change to `.spoolhq/` merges, in any project.

Limits: a formatter that rewrites `.spoolhq/` blocks its tickets until the folder is excluded. What a person merges or pushes on GitHub isn't checked. A `.gitignore` that ignores `.spoolhq/` makes git refuse the commit.

For T138: a second clone shows every approved ticket as `ready` until "done" comes from the tags. If the tags are there, starting a finished ticket is blocked with "tag ticket/T01 already exists".

For T139: moving a plan has to take `TEMPLATE.md`, `setup.json` and the spec along, and leave `status` and `tracker_ref` in the state file. The workspace's copies of the first two are ignored once `plan: repository` is set. `PlanStays` is the refusal to replace. Commands from `.spoolhq/` run unconfirmed until then.

Decisions 900–907.
