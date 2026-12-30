### T139 · Commands from a repository are confirmed, and a project can move its plan

Someone else's commands never run unseen, and today's projects can move over. *Depends on: T137 · 3 h*

- The first time, and whenever they change, the shared commands are shown and confirmed; until then no command, gate or agent starts. An unattended run pauses. The confirmation covers `commands`, `gates.acceptance.start`, `merge_policy`, `gates.secret_scan_allow` and the packages in `setup.json`. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- "Move the plan into the repository" for a project from before: one commit, with a way back while nothing else was committed.
- After this ticket, one real project is moved and used before T140 starts.

Done when:

- [ ] A cloned project runs nothing before the confirmation
- [ ] A pulled change asks again
- [ ] A moved project keeps its tickets, history and done marks
- [ ] `just lint` and `just test` pass locally, and the work is pushed
