### T172 · A line for a plan that stayed here

Opening a repository with uncommitted changes leaves its plan on this machine, also when the user chose the repository. The form says so once; afterwards only the Settings tab shows where the plan is. Left out of T170 because of its size. *Depends on: T170 · 1 h*

- **One line under the header:** "The plan is only on this machine: the repository had uncommitted changes." with "Move it into the repository", which opens the dialog that exists, and a way to dismiss it for good. Another reason than uncommitted changes is said instead.
- It shows only when the user had chosen the repository. That wish is kept in the run data, not in `project.yaml`.
- It goes after the plan was moved and after it was dismissed.

Done when:

- [ ] The line shows after opening with uncommitted changes and the repository chosen, also after a restart
- [ ] Moving the plan and dismissing the line each end it for good
- [ ] `just lint` and `just test` pass locally, and the work is pushed
