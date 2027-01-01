### T172 · A line for a plan that stayed here

Opening a repository with uncommitted changes leaves its plan on this machine, also when the user chose the repository. The form says so once; afterwards only the Settings tab shows where the plan is. Left out of T170 because of its size. *Depends on: T170 · 1 h*

- **The run data keep that the user had wanted the plan in the repository, and why it didn't get there.** It is written when the plan step of opening or creating is skipped. It isn't in `project.yaml`, and never in the repository.
- **`PlanState` gets `stayed`:** the reason, or null. It is null also when the plan is in the repository.
- **One line under the project's header, as information:** "The plan is only on this machine: the repository had uncommitted changes." For another reason, that one stands after the colon.
- **"Move it into the repository…"** opens the dialog that exists. When the plan can't be moved now, the dialog says why, as today.
- **A dismiss button**, with a name for screen readers, ends the line for good, through a thin route. Moving the plan does too, from wherever it was started.
- It doesn't show while a move is open or the plan is gone; those have their own bars.

Done when:

- [x] The line shows after opening with uncommitted changes and the repository chosen, also after a restart
- [x] Moving the plan and dismissing the line each end it for good
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

`services/projects/stayed.py` keeps the reason in `<workspace>/.spoolhq/plan-stayed.json`. The creation job writes it when its plan step is skipped, so the app and `spool init` both do. `PlanState.stayed` reads it, and it is null while the plan is in the repository. The last step of a move into the repository removes it, before the move counts as finished, so a move that was cut short does it too. `POST /api/projects/{name}/plan/stayed/dismiss` does the same.

- **App:** `StayedLine` in `features/plan-move` stands between the header and the bars, in every tab, and opens the dialog that Settings uses. When it goes, the focus goes on to the bars, where the next Tab continues.
- **Looked at** in a browser with a scratch daemon, at 1280 and 900 pixels, light and dark, and again after a restart of the daemon.

Decisions 1024 and 1025.
