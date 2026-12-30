### T139 · Commands from a repository are confirmed, and a project can move its plan

Someone else's commands never run unseen, and today's projects can move over. *Depends on: T138 · 3 h*

- **The confirmation.** For a project with its plan in the repository, the values that take effect of the shared `commands`, `gates`, `merge_policy` and `limits` and the content of `setup.json` are confirmed on this machine, in `<workspace>/.spoolhq/confirmed.json`. Until then, and after a change by anyone else, no command, gate or agent of the project starts; reading, editing and approving work. One function gives settings for running something, and it refuses otherwise. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- It is checked against the commit that the run is about to use, before a start and again for each next ticket. A run that meets an unconfirmed change pauses, uses no attempt and blocks no ticket; an unattended one goes on by itself after the confirmation, also over a restart.
- What the user changes in SpoolHQ counts as confirmed when what was there before was.
- **How it is shown.** A bar on the project's page and `spool project confirm`: every value the first time, only the changes after that, as untrusted plain text. Confirming sends the hash of what was shown.
- **Moving the plan,** both ways, in the Settings tab and as `spool project move-plan <name> --to repository|machine`: one commit each, with tickets, history and done marks kept. After a stop at any point the project loads, and moving again finishes it.
- **`spool init` opens a repository that has a plan,** with local settings only.
- `SPOOLHQ_DEV_REPO_PLAN` goes away. New projects keep their plan on the machine until T140.
- After this ticket, one real project is moved and used before T140 starts.

Done when:

- [ ] A cloned project runs nothing before the confirmation, and a pulled change asks again
- [ ] An unattended run pauses for it, loses nothing, and goes on after it
- [ ] A project moves into its repository and back with one commit each, and keeps tickets, history and done marks
- [ ] A stop during a move never loses the plan
- [ ] A clone can be opened with `spool init`
- [ ] The development variable is gone
- [ ] Projects with their plan on the machine work as before
- [ ] `just lint` and `just test` pass locally, and the work is pushed
