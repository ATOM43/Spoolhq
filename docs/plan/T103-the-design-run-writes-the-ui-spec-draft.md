### T103 · The design run writes the UI spec draft

A read-only step before the planner writes one UI spec for the whole plan, from the task and the user's screenshots, so the pages fit together. *Depends on: T101, T102 · 4 h*

- The design run: a read-only agent with the reference images, whose output is the UI spec draft (T102's format).
- It runs before the planner, from the app and from the CLI.

Done when:

- [ ] The app and the CLI both run it before the planner
- [ ] Invalid output is retried once
- [ ] "No UI" still plans
- [ ] An edited draft is kept
- [ ] Unchanged inputs skip the run
- [ ] Every image is mapped or flagged
- [ ] Assumptions are listed in the draft
- [ ] A model that can't read images gives a clear error
- [ ] Lint and tests pass, and CI is green on Linux
