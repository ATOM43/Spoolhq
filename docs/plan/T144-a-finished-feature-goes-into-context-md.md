### T144 · A finished feature goes into CONTEXT.md

The description of the product never goes stale. *Depends on: T142 · 3 h*

- When the last ticket of a feature merges, a short run writes the changed lines of `CONTEXT.md` from the brief and what was built. Code decides when, checks that only related parts changed, and commits. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- The user can see, edit and undo the change. It never blocks a run.

Done when:

- [ ] A finished feature is described in the present tense
- [ ] A cancelled feature changes nothing
- [ ] A failed run leaves the text as it was and says so
- [ ] `just lint` and `just test` pass locally, and the work is pushed
