### T145 · Report bug

Bugs get their own short way in, in the daemon, the CLI and the app. *Depends on: T142, T143 · 3 h*

- What happened, what was expected, how to get there, as `bugs/B01-<slug>.md`. One ticket, or several when the planner says so. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- In the app, Bug is a kind in the New work dialog and not a button of its own.
- `CONTEXT.md` isn't changed.

Done when:

- [ ] A report becomes a draft ticket that states the expected behaviour in its first item
- [ ] A missing expectation is asked for
- [ ] The ticket links to the report
- [ ] `just lint` and `just test` pass locally, and the work is pushed
