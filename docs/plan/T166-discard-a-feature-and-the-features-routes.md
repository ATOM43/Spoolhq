### T166 · Discard a feature, and the features' routes

Left out of T142 because of its size; T143 needs both. A feature's drafts block every other plan, and nothing can discard them. *Depends on: T142 · 2 h*

- **Discarding** removes the brief's draft and every draft ticket of the feature, edited ones too. It only removes drafts on this machine: no approved ticket, no file in the repository, no commit. `plan.json` goes only when it is the plan of this feature. Everything goes or nothing does.
- It returns the removed tickets and which were edited: the hash isn't the one in `plan.json`, or there is none. It takes the ids of the edited drafts that the user agreed to lose. When they aren't the present ones, nothing changes: "The drafts of F01 changed. Look at them again".
- **Refused,** with nothing changed: an approved ticket, or a brief in the repository ("F01 is approved and can't be discarded"); a ticket of something else that depends on one of the drafts ("T40 depends on T34, which belongs to F01. Change T40 first", all of them named); a draft ticket file that can't be read, with its name; in the daemon while planning goes on ("Cancel planning first"), the plan is being moved or the project deleted. A ticket run may go on beside it.
- **Briefs that can't be read** don't leave the user stuck. A damaged draft can be discarded by its id, with its draft tickets. When the repository has another brief with the id, only the draft file and the draft tickets here go, and the message about the two says so. A file whose name holds no valid id stays a case for the user.
- **Editing** changes the title, the text or both; file name and id stay. It takes the brief's ETag, and an old one changes nothing.
- **CLI**: `spool feature discard <project> <id> [--yes]` asks "Discard F01 · Loan reminders and its 3 drafts? 1 was edited by you: T34." and refuses without a terminal and `--yes`. `edit` gets `--title`. `show` says what stands in the way of planning, editing and discarding.
- **Routes** under `/api/projects/{name}/features`: list, add, show, edit, plan and discard. `GET /{id}` has `plan_blocked`, `edit_blocked` and `discard_blocked`, a text or null, from the same code that refuses the action, work going on in the daemon included. Unknown: 404. A title or text that isn't allowed: 422 with every problem. Another refusal: 409 with the CLI's words.
- Not here: the app's screens (T143) and the UI spec of a discarded feature (T165).

Done when:

- [x] Discarding with none, some and all drafts edited, and with an approved ticket, does what it says
- [x] Nothing in the repository and no approved ticket changes by discarding
- [x] After discarding, another feature can be planned
- [x] An edit with an old ETag, and a discard with an old list, change nothing
- [x] The routes give the same result and the same refusals as the CLI
- [x] `GET /{id}` says why planning, editing or discarding isn't possible
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- **Discarding** is `services/planner/discarding.py`: what lies only on this machine (`feature_drafts`), whether it can go (`check_discardable`) and the removal (`discard_feature`). It reads the draft files as if there were no repository, so a teammate's ticket with the same number is no obstacle. A link is refused, never followed.
- **The reasons** are `services/runloop/features.py`. It calls the same checks as the actions and adds the daemon's work. The checks of a plan moved out of `planning.py` into `runloop/plan_checks.py`, which `PlanJobs.start` and `spool feature show` share.
- **Routes** in `api/routers/features.py`. `GET /{id}` answers for a brief that can't be read too, with empty fields and its errors: without the ids of the edited drafts nobody could discard it.
- **Faults found on the way**: `replace_all` said "nothing changed" when only a backup couldn't be removed; a planner could write its tickets for a new feature that got the number of a discarded one; a key in a damaged brief could send control characters to the terminal.
- **From the cut patch**: the shape of the router, the ETag of a brief and `FeatureId`. New: the list of edited drafts, the three reasons, damaged and doubled briefs, links, and discarding as a POST. The patch's route held the planner's lock while it waited for the ticket lock, and saving the UI spec takes the two the other way around, so both could have waited forever. Here the check runs under the ticket lock.
- **By hand**, with a scratch home, project and daemon and hand-written drafts: add, show, edit and discard, in the CLI at a terminal and without one, and with the routes. No model ran.
- 828 added and 74 deleted lines without tests, docs and generated files.

**Known limit**: when someone deleted a brief by hand and left its drafts, the feature is unknown, so the drafts have to be deleted by hand too.

Decisions 977–983.
