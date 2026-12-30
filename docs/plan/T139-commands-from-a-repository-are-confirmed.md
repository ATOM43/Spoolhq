### T139 · Commands from a repository are confirmed

Someone else's commands never run unseen. *Depends on: T138 · 3 h*

- **The confirmation.** For a project with its plan in the repository, the values that take effect of the shared `commands`, `gates`, `merge_policy` and `limits` and the content of `setup.json` are confirmed on this machine, in `<workspace>/.spoolhq/confirmed.json`. Until then, and after a change by anyone else, no command, gate or agent of the project starts; reading, editing and approving work. One function gives settings for running something, and it refuses otherwise. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- It is checked against the commit that the run is about to use, before a start and again for each next ticket. A run that meets an unconfirmed change pauses, uses no attempt and blocks no ticket; an unattended one goes on by itself after the confirmation, also over a restart.
- What the user changes in SpoolHQ counts as confirmed when what was there before was.
- **How it is shown.** A bar on the project's page and `spool project confirm`: every value the first time, only the changes after that, as untrusted plain text. Confirming sends the hash of what was shown.
- **`spool init` opens a repository that has a plan,** with local settings only.
- Moving a plan became [T159](T159-a-project-can-move-its-plan.md), since both together were too big. Until then `SPOOLHQ_DEV_REPO_PLAN=1` is needed only for a project whose repository has no plan yet. New projects keep their plan on the machine until T140.

Done when:

- [x] A cloned project runs nothing before the confirmation, and a pulled change asks again
- [x] An unattended run pauses for it, loses nothing, and goes on after it
- [x] A clone can be opened with `spool init`
- [x] A repository with a plan needs no development variable
- [x] Projects with their plan on the machine work as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Done on 2026-12-30, at about 1,000 added source lines without the move, which is T159.

- `services/projects/confirmed.py` has the values, their hash and the texts that are safe to show; `settings_to_run` in `workspace.py` is the one gate. It checks the same `Plan` object, so the same commit, that the settings come from.
- `services/runloop/confirming.py` pauses a run before its next ticket and lets an unattended one go on. The paused ticket has a run without an attempt or a worktree; resuming starts it from the beginning, or as `pr_changes` when it came from the unblock queue.
- `tests/api/test_nothing_runs_unseen.py` lists every API route and CLI command. A new one fails the test until it is sorted in.
- `spool init` on a repository with a plan, `spool project confirm`, `POST /api/projects/{name}/confirm`, and the bar on the project's page.

Limits: an update of SpoolHQ that adds a covered setting, or changes a default, asks again. `POST …/agents/test` isn't held back: it sends one request to the model in this machine's own settings, outside the project. A plan's status in the app is read when the page loads or an event arrives, so a change that someone pushes shows at the next start at the latest.

For T140 and T157: `open_repository` in `workspace.py` makes the workspace, and `has_plan` in `services/creation/request.py` tells whether a repository has a plan; `check_request` and `inspect_repo` refuse one with "Open it with spool init for now", which T140 replaces. Whatever T157 or a later ticket starts by itself has to take its settings from `settings_to_run`.

Decisions 917–924.
