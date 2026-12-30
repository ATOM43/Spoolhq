### T157 · The plan isn't in a ticket's worktree

Formatters, checks and agents never meet the plan's files. *Depends on: T137 · 2.5 h*

Many projects check or format every file, for example with `prettier --check .`. With the plan in `.spoolhq/`, such a check also looks at the plan's files and fails, and the agent may not change them. A formatter rewrites them, and the last check refuses the merge. Either way every ticket of that project blocks.

- **A new worktree without the plan.** When the base commit has a `.spoolhq/`, wherever the project's plan is, a ticket's worktree has no `.spoolhq/` on disk, while its index and commits keep it. Git's sparse checkout does it with a pattern file in the worktree's own git folder and `-c core.sparseCheckout=true -c core.sparseCheckoutCone=false` on the command line. No git config is written.
  - A repository that uses sparse checkout itself gets the worktree as today, and the run log says so once.
  - A worktree from before this ticket stays as it is and works as today.
  - Temporary worktrees in which SpoolHQ commits the plan itself always have the folder.
- **The two options go on by themselves.** `run_git` adds them to a command that writes the worktree (`checkout`, `switch`, `restore`, `reset`, `merge`, `read-tree`, `stash`, `rebase`, `cherry-pick`) when it runs in a worktree with SpoolHQ's pattern file, recognised by its first line. `git add` never gets them.
- **What turns up in the folder anyway** is removed at every place where T133 looks for new git repositories, without git and without following a link. The folder's index entries are put back to the branch's own last commit and hidden again, always: when someone writes a plan file and deletes it, git drops the mark that hides it, and the next `git add -A` would commit the plan's real file as deleted. The run log and a warning on the attempt name the files; the attempt goes on. What can't be removed blocks the ticket with the path.
- **The guards of T137 stay** as the last line for everything that gets into a commit. In a worktree that hides the folder, SpoolHQ itself takes a change to the plan out of the branch and doesn't ask the agent for it.
- **A merge conflict in the plan** can't come from a ticket. If git reports one, the default branch's side is taken for `.spoolhq/`, and only other conflicts go to the resolver.
- **The plan is committed even when `.gitignore` covers it**, only for the exact files that SpoolHQ writes, in `commit_files`.
- **The implementer's prompt** no longer lists `.spoolhq/` as something to leave alone when the worktree doesn't have it. It says in one line that SpoolHQ keeps the plan and the ticket is in the prompt.

Done when:

- [x] A project whose checks and formatter look at every file delivers tickets with its plan in the repository
- [x] No step of a ticket brings a plan file to the disk, and every commit keeps the plan complete
- [x] What an agent writes there disappears with a warning, costs no attempt and never reaches main
- [x] No git config changes
- [x] Projects without a plan in the repository work as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Done on 2026-12-30.

- `services/git/sparse.py` has the pattern file and the options; it runs no git. `services/git/plan_folder.py` empties the folder, sets its index entries again and settles a merge conflict in it.
- `WorktreeManager.create` makes the worktree without the folder; `run_git` adds the options to the commands that write one.
- `runloop/gitlink.py` clears the folder wherever it looks for new repositories. `take_out_plan` in `runloop/lock_commits.py` takes a plan change out of the branch.
- `tests/services/git/test_plan_folder.py` has each git step on its own; `tests/services/runloop/test_plan_not_in_worktree.py` has the whole runs. Both also pass with git 2.36.0.
- The tests of T137's guards now run in a repository that uses sparse checkout itself, the case in which the plan is still on disk.

Limits: a project without a plan runs one more git command per worktree, a read-only `git ls-tree`. A worktree made before main had a `.spoolhq/` shows the folder once main is merged in. In a repository with its own sparse checkout, tools still meet the plan's files.

For T159: a move adds `.spoolhq/` to main, so a ticket whose worktree is older keeps the behaviour from before.

Decisions 925–929.
