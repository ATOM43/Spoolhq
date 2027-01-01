### T168 · Remove the drafting of single tickets

With T143 the app has New work, and nothing in it asks the planner for single tickets any more. The daemon and the CLI still can. *Depends on: T143 · 1.5 h*

- The daemon's draft jobs, their routes, their prompt and their CLI command go.
- What other code shares with them stays.
- Old runs of the kind `draft` can still be opened.

Done when:

- [ ] No route, command or prompt for it is left
- [ ] An old draft run still replays
- [ ] `just lint` and `just test` pass locally, and the work is pushed
