### T159 · A project can move its plan

Today's projects can put their plan into the repository, and take it back. *Depends on: T139 · 2.5 h*

Split off from T139, which got too big. Always possible while no run is active, paused or waiting and no ticket waits for approval; in the Settings tab and as `spool project move-plan <name> --to repository|machine`. ([design](../design/open-project-and-the-plan-in-the-repository.md))

- **Into the repository.** Checked first: a clean checkout, `catch_up`, no `.spoolhq/` on the default branch, the limits of files and size. Then one commit, `docs: move SpoolHQ's plan into the repository`: approved tickets without `status` and `tracker_ref`, `CONTEXT.md` unless it is the starter text, the shared settings with their comments as far as they can be kept, `TEMPLATE.md` and `setup.json`. Drafts stay on the machine.
- **Every finished ticket needs its proof in main's history.** When its tag is missing and the run log knows its commit and that commit is in main, SpoolHQ sets the tag. Without any proof the same commit gets a progress note: "Finished before the plan moved into the repository on <date>".
- Blocked and ready tickets keep their status and tracker reference in the state file. Run history, transcripts and kept work stay.
- The machine's `project.yaml` keeps only local settings and gets `plan: repository`. The old plan files go to `<workspace>/.spoolhq/before-move/`, replaced by the next move.
- **Back to the machine:** the same the other way, one commit that removes `.spoolhq/`. Every ticket's file gets its status again, `done` included. The question before it says that teammates then no longer see the plan.
- Before the move, the project's format check and lint run once on a copy with the plan in it, when the commands are confirmed. If they pass without the plan and fail with it, the question says: "Your own checks complain about .spoolhq/. Exclude that folder in their settings, or your CI may fail." It doesn't stop the move.
- The question before a move into the repository says what will be committed, and: "If this repository is public, everyone can read the tickets and the spec."
- **A stop at any point:** the project loads, and moving again finishes it without a second commit. The plan is never in neither place.
- The move confirms the commands when they were the user's own (T139's rule for the user's changes): the values of a plan on the machine are.
- Setting `plan` by hand stays refused, and the message names the command. `SPOOLHQ_DEV_REPO_PLAN` goes away, with its docs.
- After this ticket, one real project is moved and used before T140 starts.

Done when:

- [ ] A project moves into its repository and back with one commit each, and keeps tickets, history and done marks, also in a fresh clone
- [ ] Tickets in every status that allows it, tracker references, comments, Windows line endings, drafts and a starter spec are the same after both moves
- [ ] A stop after each step of both moves never loses the plan, and moving again leaves one commit
- [ ] A dirty checkout, an active run, a ticket waiting for approval, a `.spoolhq/` that is there, a protected branch and a failed push are refused, with everything as before
- [ ] The app shows the question, the error and the result
- [ ] The development variable is gone
- [ ] Projects with their plan on the machine work as before
- [ ] `just lint` and `just test` pass locally, and the work is pushed
