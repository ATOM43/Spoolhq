### T143 · New work in the app

The daemon and the CLI can add, edit, plan and discard features, and the app knows nothing of them. This adds the button New work with its dialog, and features in the Tickets tab. *Depends on: T141, T142, T164, T165, T166 · 3.5 h*

- **Small additions in the daemon.** `ProjectDetail` gets `first_plan`: no ticket is approved, `CONTEXT.md` wasn't drafted from the code, and the repository has no code yet or SpoolHQ put a template into it. The view of a plan run gets `feature`, the id it planned or null, from an event that the run writes at its start. A reference image named for another feature, like `F02-…`, isn't sent to a feature's design run.
- **Which button.** With `first_plan` it is **Generate plan**, where it is today. Otherwise it is **New work**: in the Tickets tab beside Add ticket, in its empty state, and in the Spec tab, where Re-plan goes. It works while a ticket runs. T141's rule that sends people to "Describe it" goes. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- **The dialog New work**, a slice `features/new-work`. The kinds are a list in the code, and Feature is the only one, so there is no choice yet and nothing hints at others. A title (80 characters), what it should do (20,000), and screenshots, each with "How it looks now" or "How it should look". **Plan feature** saves the brief, adds the screenshots as `F01-<name>` one after the other and starts the planner; **Save for later** leaves the planning out. When a step fails, the dialog stays open, says which one and why, and trying again goes on from there. Why planning isn't possible is known before the brief exists, where the app can know it. "Plan everything in CONTEXT.md instead" shows only in a project without an approved ticket whose `CONTEXT.md` wasn't drafted from the code.
- **Features in the Tickets tab.** A row per brief without tickets, with Plan, Edit and Discard. The draft banner names the feature; Re-plan and Retry stay with what was planned. The list can be grouped by feature, remembered per project on this computer. An id opens its brief, read-only once approved. Discard names the edited drafts and asks again when they changed. A brief that can't be read or is gone has a row with its errors. An edit with an old ETag offers Reload or Keep mine.
- **"Describe it" goes from the app.** Add ticket stays as the form for one ticket by hand. The daemon's part goes with T168, and a draft job that the CLI started still shows.
- **Look and behaviour.** Only tokens and components of the design system; status as icon and label; an empty, a loading and an error state for every part; every disabled control says why; the keyboard reaches everything; errors are announced. Titles, texts and errors are untrusted.
- Over about 1,200 changed lines without tests, docs, generated files and deleted lines, "Group by: Feature" becomes a ticket of its own, right after this one.
- Not here: bugs (T145), the UI draft after discarding (T167), drafting in the daemon (T168).

Done when:

- [ ] A new project shows Generate plan, and an existing one New work
- [ ] A feature can be written, planned, read, edited and discarded without the CLI
- [ ] It works while a ticket runs
- [ ] The brief can have screenshots, and the design run gets only those that belong to it
- [ ] The draft shows what the planner understood, and Re-plan stays with the feature
- [ ] A failed step loses no text and makes nothing twice
- [ ] No way leads to "Describe it" any more
- [ ] `just lint` and `just test` pass locally, and the work is pushed
