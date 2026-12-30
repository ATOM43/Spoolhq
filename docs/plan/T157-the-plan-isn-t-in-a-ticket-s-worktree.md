### T157 · The plan isn't in a ticket's worktree

Formatters, checks and agents never meet the plan's files. *Depends on: T137 · 2.5 h*

- A ticket's worktree has no `.spoolhq/` on disk, while its commits keep it. Git's sparse checkout does this with a pattern file in the worktree's own git folder and `-c core.sparseCheckout=true -c core.sparseCheckoutCone=false` on SpoolHQ's git commands there. Nothing is written to the repository's or the user's git config.
- A repository that uses sparse checkout itself is left as it is, and the guards of T137 still hold.
- The plan is committed even when `.gitignore` covers it.

Done when:

- [ ] A project whose format check covers every file delivers a ticket
- [ ] A merge of main that changes the plan brings no file back
- [ ] The agent's own `git status` is clean
- [ ] Every guard from T137 still catches a file written there
- [ ] `just lint` and `just test` pass locally, and the work is pushed
