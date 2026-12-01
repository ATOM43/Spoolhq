### T15 · Planner agent

From a spec to a ticket plan you approve. *Depends on: T06, T09 · 3.5 h*

- Reads `CONTEXT.md` and the chosen template's description; writes draft tickets with scope, dependencies, estimate, "Done when" and `review_required`.
- Output is JSON checked against the ticket schema and the graph rules from T06, then written as draft files.
- Nothing runs until `orch plan approve`. Re-planning keeps tickets the user has edited.
- Planning rules (ticket size, one branch per ticket, tests in every ticket) live in an editable prompt file.

Done when:

- [ ] Given the dashboard spec, the plan validates with no cycles and every ticket has a "Done when"
- [ ] A ticket the user edited survives a re-plan unchanged
