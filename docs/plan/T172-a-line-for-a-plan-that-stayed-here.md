### T172 · A line for a plan that stayed here

Opening a repository with uncommitted changes leaves its plan on this machine, also when the user chose the repository. The form says so once; afterwards only the Settings tab shows where the plan is. Left out of T170 because of its size. *Depends on: T170 · 1 h*

- **The run data keep that the user had wanted the plan in the repository, and why it didn't get there.** It is written when the plan step of opening or creating is skipped. It isn't in `project.yaml`, and never in the repository.
- **`PlanState` gets `stayed`:** the reason, or null. It is null also when the plan is in the repository.
- **One line under the project's header, as information:** "The plan is only on this machine: the repository had uncommitted changes." For another reason, that one stands after the colon.
- **"Move it into the repository…"** opens the dialog that exists. When the plan can't be moved now, the dialog says why, as today.
- **A dismiss button**, with a name for screen readers, ends the line for good, through a thin route. Moving the plan does too, from wherever it was started.
- It doesn't show while a move is open or the plan is gone; those have their own bars.

Done when:

- [ ] The line shows after opening with uncommitted changes and the repository chosen, also after a restart
- [ ] Moving the plan and dismissing the line each end it for good
- [ ] `just lint` and `just test` pass locally, and the work is pushed
