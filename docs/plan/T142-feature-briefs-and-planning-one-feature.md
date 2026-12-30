### T142 · Feature briefs, and planning one feature

Plan one feature beside the tickets that exist, in the daemon and the CLI. *Depends on: T137 · 4 h*

- A brief is a file `features/F01-<slug>.md`. The planner covers the brief's parts, with `CONTEXT.md` as background, and the tickets name their feature. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- The design run looks only at the screens the feature touches.
- Re-planning replaces only drafts of the same feature. New tickets may depend on older ones that aren't done.

Done when:

- [ ] A brief becomes draft tickets while another ticket runs
- [ ] Approved and finished tickets stay untouched
- [ ] Every part of the brief has a check or a reason
- [ ] A small brief gives one ticket
- [ ] `just lint` and `just test` pass locally, and the work is pushed
