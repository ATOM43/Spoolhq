### T122 · Delete a project

A project can be created but never deleted; delete SpoolHQ's own data, and the repository only when the user asks for it. *Depends on: T121 · 2 h*

- Refused with a reason while a run, a plan, a draft or the creation works; nothing new starts during a deletion.
- Worktrees and marked branches, run log and event streams, workspace, gate cache, in that order; symlinks are never followed and what can't be deleted is named.
- The repository goes last, only when every rule for its folder holds and the project's name was typed.
- `GET …/deletion`, `POST …/delete` and `spool project delete`.
- "Delete project" at the end of the Settings tab and "Delete project…" in the menu of every project card on Home, with one dialog; also for a project that doesn't load.

Done when:

- [ ] A project can be deleted from Home and from its Settings tab, with the same dialog
- [ ] A project can be deleted in the app and in the CLI, and is gone from Home, the disk and the run registry
- [x] The repository stays unless the box is ticked and the name typed
- [x] The home folder, a shared folder or a symlink can never be deleted as a repository
- [x] Deleting is refused, with a reason, while something works on the project
- [x] A broken project can be deleted
- [x] A new project with the same name starts empty
- [ ] A disabled delete says why
- [ ] Lint and tests pass, and CI is green on Linux

## Progress

- Daemon: `services/deletion/` finds what would go (`report.py`) and deletes it (`delete.py`); `services/runloop/deleting.py` holds the project first and looks for work second, under the locks that whatever starts work takes (`refuse_deleted` in `lock.py`). Deleting a tree moved from `services/git/worktrees.py` to `remove.py`.
- Desktop: `features/project-delete` (section, dialog, list of what is left), used by the Settings tab and by the menu of each card on Home. `deleteBlocker` gives both the same reason. The project list doesn't say that a plan is being generated, so a card asks for the plan while its menu is open. A project page whose project is gone goes Home.
- Looked at in a headless browser with the real daemon, scratch projects and a strict CSP, in place of the Tauri window: both menus, the dialog with and without the box, a refusal, deletions from Home and Settings, a broken project. Fixed because of it: "0 worktrees" is no longer listed, and a checkbox that can't be ticked looks it.
- Fixed on the way, since a deletion makes them reachable: clearing a read-only flag followed symlinks out of the tree; opening a run log or a lock created missing parent folders, which could bring a deleted workspace back; the app resumed a project's events by name, so a new project of that name would have missed its first ones.
- Settled where the ticket was silent: the command is `spool project delete`, in the existing group. The repository is also refused when it holds the worktrees folder, lies in SpoolHQ's own folders, keeps its git data elsewhere, or another project's settings can't be read, since that project may use it.
- Known limits: with a second project in the same repository, a marked branch without a worktree stays, since its marker doesn't say whose it is. When `project.yaml` can't be parsed, the repository isn't known, so its `feat/…` branches stay.
- Decisions 778 and 779.
