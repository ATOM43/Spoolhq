### T170 · Opening a project is never blocked

Opening existing code needs all three commands, a clean checkout, and commands that pass on the last commit; if one fails, the project is rolled back, and afterwards the app has no place to change the commands. Now each step asks only for what it needs: opening existing code needs a repository with a commit, a branch and a name. *Depends on: T140, T143 · 3 h*

- **Commands are optional for existing code.** `source: existing` takes none, some or all of install, lint and test, in the API, the app and `spool init`. A template still brings its own. The form still fills in what was found and says "Found in justfile" or "SpoolHQ found no commands. You can set them later in Settings." The button is never disabled because of them. A command that isn't allowed is still refused at its field.
- **They are checked afterwards.** For `existing`, "Check commands" is the last step, when the project is complete. A failure, a timeout or a program that can't start rolls nothing back: the step is skipped with the message, and the project opens. The others are still checked, but lint and test aren't when install failed. Cancelling during this step stops the command and keeps the project ("Skip the check"); cancelling before that undoes everything. Templates and new projects stay as they are.
- **What a check leaves.** `.spoolhq/commands-check.json` in the run data, only on this machine: per command its text, the status, the commit, the time and the last 4,000 characters of output. An entry counts only while the command's text is the same. It goes when the command passes a check, or when a ticket is merged after its gate of that name passed. `ProjectDetail` gets `commands_check`, the failed entries that count.
- **Uncommitted changes.** Opening doesn't look for a clean checkout any more, for `existing` and for `plan`. The form shows them as information: "3 uncommitted changes on main. Opening changes nothing in them." When the plan is meant for the repository, that step is skipped, and the plan is on this machine. Starting a run, merging, approving and moving the plan keep their checks, and their messages say what has to be done and name the files. SpoolHQ never commits, stashes or removes the user's changes.
- **In the project.** An amber bar for commands that fail, with the output, "Check again" and "Open Settings". Starting a run while the test command is among them asks once per start; the API doesn't refuse it. Without a test command the message everywhere is "This project has no test command yet. Set it in Settings", with a link. Saved briefs, describing the project and editing work without it; planning and running don't, until [T171](T171-a-setup-ticket-for-existing-code.md). An empty repository still gets its stack chosen.
- **Settings, a section Commands.** Install, lint and test, each with its value or "Not set", a field and "Check", which runs it on the last commit in a temporary copy and shows the output. Save writes `project.yaml` through the code that other settings use. A command that the user saves here is confirmed by that, and by nothing else. While a run is active the fields are read-only, with the reason. Other commands are listed with "Change it in project.yaml".
- Over about 1,200 changed lines without tests, docs, generated files and deleted lines, the line for a plan that stayed here becomes a ticket of its own. It did: [T172](T172-a-line-for-a-plan-that-stayed-here.md).
- Not here: the setup ticket (T171), grouping (T169).

Done when:

- [x] Existing code opens without any command
- [x] It opens with uncommitted changes, and they are untouched
- [x] It opens with a failing test, and the project says so
- [x] The check can be skipped without losing the project
- [x] Commands can be seen, changed and checked in Settings
- [x] Runs, merges and commits of the plan are as strict as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Opening existing code needs a repository with a commit, a branch and a name. `services/creation/checks.py` holds everything about checking commands: the temporary worktree, the shared check that opening and Settings use, and `CommandChecks`, the daemon's jobs. `services/projects/commands_check.py` keeps what failed. The creation job has a flag `complete`; from then on nothing undoes the project, and a cancel only ends the check.

- **API:** `POST`, `GET …/commands/check` and `…/check/cancel` replace `…/commands/test`. `ProjectDetail.commands_check`, `JobView.complete`, `StepView.failed` and `FoundPlanView.dirty` are new. Saving other commands during a run is 409.
- **App:** the slice `features/project-commands` has the Commands section in Settings, the amber bar and the question before a start (Run next, Run all, Run this ticket). Refusals over an unclean checkout keep their lines, so each file is on its own.
- **Left out:** the line for a plan that stayed on this machine, because of the size. It is [T172](T172-a-line-for-a-plan-that-stayed-here.md).
- **Not asked before a start:** unblocking a ticket and resuming a run.
- No model ran. The form, the bar and the section were looked at in a browser at 1280 and 900 pixels with a scratch daemon.

Decisions 1000–1008.
