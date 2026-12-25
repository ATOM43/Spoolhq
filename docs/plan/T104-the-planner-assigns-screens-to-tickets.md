### T104 · The planner assigns screens to tickets

The planner says in fields which ticket builds which screen, and code checks it. *Depends on: T103, T111 · 3 h*

- Two ticket fields, `screens` and `ui_shell`, from the planner's answer and in the ticket file only when set.
- Checks on the answer together with the kept open tickets; what has one right answer is fixed by code, with a line in the run's events.
- A screen that no ticket builds is asked about once more, then shown as a warning.
- The draft is checked again against `UI.md` as it is now, in the overview and at approval.
- The fields in the ticket drawer, the warnings in the draft banner, the screens in `spool plan show`.

Done when:

- [x] Every ticket of a plan with a UI spec records its screens, and one ticket records that it builds the shell
- [x] An unknown screen never gets past approval
- [x] A new or changed screen without a ticket is asked for once more, and is then shown as a warning
- [x] With a new shell, every other ticket with screens waits for the shell ticket
- [x] An existing screen or shell gets no ticket
- [x] Projects without a UI, and existing tickets, behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Daemon: `services/planner/screens.py` (all checks, pure), called from `check_plan` on the answer and from `screen_findings` in `store.py` on the draft; the retry with the first answer kept in `planner.py`; `screens` and `ui_shell` in `TicketMeta` and `PlannedTicket`; the prompt's UI spec part.
- `plan.json` gets `ui_spec: {"done": [...]}` for a plan made with a UI spec (794).
- Desktop: two lines under Scope in the drawer; `uncovered_screens` and `ui_shell` in the draft banner.
- Tried with the fake runner's `ui-spec` scenario, which now has its own plan (`plan-ui.jsonl`): the history page got its missing dependency on the shell ticket, and after renaming its screen in `UI.md` approval was refused in the CLI and the API, then worked once the name was back.
- Settled where the ticket was silent: the first answer is also kept when the second run ends early, the token budget is used up, or the second answer has items to fix by hand (793). Two kept tickets that both build the shell are only a warning, since the planner can't change them. A repeated id in the planner's answer is dropped; in a ticket file it is an error.
- Known limit: a workspace's own `prompts/planner.md.j2` has to ask for the two fields, or a plan with a `new` or `changed` shell is refused after the retry.
- Decisions 792 to 794.
