### T159 · A project can move its plan

Today's projects can put their plan into the repository, and take it back. *Depends on: T139, T157 · 2.5 h*

Split off from T139, which got too big. Reading, editing, approving, done marks, the confirmation and hiding the folder from tickets work already; nothing moves a plan yet. ([design](../design/open-project-and-the-plan-in-the-repository.md))

- **One function for each direction,** in a new package `services/moving/`, used by the daemon and the CLI.
- **Refused, with nothing changed and a message that says what to do:** a run is active, paused or waiting; planning, drafting or writing acceptance cases is going on; the project is being created or deleted; a ticket is `running` or `awaiting_approval`; the plan is already there; a ticket file, the settings or the state file can't be read; the checkout isn't clean or an operation is in progress; with a remote, `catch_up` fails; into the repository, the default branch has a `.spoolhq/` in any spelling or the plan is over the limits; out of it, the plan has a refused file. While it moves, nothing starts in the project: the same mark as deleting, with the reason "the plan is being moved".
- **Into the repository, in this order:**
  1. Copy the plan's files on this machine, `project.yaml` included, to `<workspace>/.spoolhq/before-move/`. An earlier copy is replaced only once the new one is complete.
  2. The proof for each `done` ticket: its tag or progress note in the default branch's history, else a local tag on the commit the `integrations` journal has, when that is in the history and no such tag exists elsewhere, else a progress note in the commit of step 4: "Finished before the plan moved into the repository on <date>".
  3. Write `ticket-state.json`: the status and tracker reference of every approved ticket that isn't done.
  4. One commit through `change_plan`, `docs: move SpoolHQ's plan into the repository`: approved tickets without `status` and `tracker_ref`, `CONTEXT.md` unless it is the starter text, the shared settings with their comments and key order, `TEMPLATE.md` and `setup.json`. `.spoolhq/project.yaml` is always written.
  5. Confirm the values of exactly this commit: they were the user's own.
  6. Write the machine's `project.yaml` in one step: the local settings with their comments, and `plan: repository`. This is the moment of the move.
  7. Remove the approved tickets, `TEMPLATE.md`, `setup.json` and the spec on the machine. Drafts stay, and so does a starter spec.
- **Back to the machine, in this order:**
  1. Copy the committed files and the machine's `project.yaml` to `before-move/`.
  2. Write the approved tickets with their status, `done` included, and tracker reference, then the spec, `TEMPLATE.md` and `setup.json`. An own spec draft is not overwritten: the move is refused and says to approve or remove it.
  3. Write `project.yaml` with both parts and without `plan`. This is the moment of the move.
  4. One commit, `docs: move SpoolHQ's plan out of the repository`, that removes everything in `.spoolhq/`.
  5. Remove `ticket-state.json` and `confirmed.json`.
- **A failure** before the moment, or of the commit that removes the plan, leaves the plan where it was. Tags that were set may stay, since they are true.
- **After a stop anywhere** the project loads, and the same command finishes the move. `<workspace>/.spoolhq/move.json` says the direction. The daemon finishes an open move when it starts, before anything of the project runs; if it can't, nothing of the project runs before "Move again" worked. A commit that is there isn't made again. The user's own edits since then are committed on top; a file that someone else changed stops the move, which names it.
- **A plan that someone else moved out:** loading says how to keep working with it on this machine, and `--to machine` takes the plan from the last commit that had it, without a commit. Its commands count as confirmed only if they are what the user had confirmed.
- **Worktrees from before the move:** when `merge_in` brings `.spoolhq/` into a worktree whose own commit has none, the pattern file is written before the merge. A repository with its own sparse checkout stays as it is.
- **CLI:** `spool project move-plan <name> --to repository|machine [--yes]`. It asks first. It goes through the daemon when that runs, otherwise it holds the daemon's lock.
- **API and app:** one route to move, and one that says what would happen: the files, the number of tickets and why it can't be done now. In the Settings tab a section "Where the plan is" with the current place, one button and a dialog that says what everyone can read afterwards. If the ticket gets over about 1,000 changed lines, this becomes a ticket of its own.
- Setting `plan` by hand stays refused, and the message names the command. `SPOOLHQ_DEV_REPO_PLAN` goes away, with its docs.
- After this ticket, one real project is moved and used before T140 starts.

Done when:

- [x] A project moves into its repository and back with one commit each, and keeps tickets, history and done marks, also in a fresh clone
- [x] Every ticket status, tracker references, comments, Windows line endings, drafts and a starter spec survive both moves
- [x] A stop after each step never loses the plan, and moving again finishes it with one commit
- [x] Every refusal leaves everything as before and says what to do
- [x] A ticket that was blocked before the move can be finished after it
- [x] Someone whose teammate moved the plan out gets it back on their machine
- [x] The app shows the question, the error and the result, or that part is filed as T160
- [x] The development variable is gone, and projects with their plan on the machine work as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- **What changed.** `spool project move-plan <name> --to repository|machine` and the routes `GET` and `POST /api/projects/{name}/plan/move` move a plan, with one commit each way. The steps are in `services/moving/`, the text cut of `project.yaml` in `services/projects/cut.py`, the open move in `services/projects/open_move.py`. A project whose plan someone else moved out says how to keep it. `SPOOLHQ_DEV_REPO_PLAN` is gone.
- **Size.** About 1,600 changed lines without tests and docs, so the app's part is [T160](T160-moving-the-plan-in-the-app.md). Its routes are here, because the CLI needs them.
- **What a stop leaves.** Into the repository: after steps 1 to 3 the plan is on the machine and nothing is committed; after 4 and 5 the commit is there and the plan still counts on the machine; after 6 it counts in the repository, with leftover copies here. Back: after 1 and 2 the plan is in the repository, with copies here that count for nothing; after 3 it is on the machine and `.spoolhq/` is still in the repository; after 4 only the state files are left. Every time the project loads, nothing of it runs, and the same command or the daemon's next start finishes the move.
- **Not the same bytes after there and back**, but the same values: see the list in [Moving the plan](../project-yaml.md#moving-the-plan).
- **Tests.** A project with one of everything goes in and back, locally and with a remote; a stop after each step in both directions; an edit by the user and one by someone else after such a stop; each refusal with every file, branch and tag as before; a fresh clone; a teammate's project after the plan was moved out; a ticket that was blocked before the move, with a check that looks at every file. A real `spool` with a scratch home moved a generated project in and back without a difference.
- **Not done.** No real project was moved yet; that is planned before T140.
- **Decisions.** 930–939.
