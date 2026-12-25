### T111 · The design run starts from the existing UI

In a repo that already has a UI, the design run describes what is there first, so new screens join it instead of replacing it. *Depends on: T103 · 3 h*

- The design run lists the current screens, with their routes and source files, before it adds or changes any.
- A re-plan describes the app from the code again, and code compares the new spec with the old one.

Done when:

- [x] In a repo with a UI, the current screens are listed with their real routes and source files
- [x] A source file that doesn't exist is an error
- [x] A new screen names the screen that leads to it
- [x] A UI fix gives no new screens
- [x] A re-plan lists what changed since the last spec, and describes the screens from the code
- [x] Lint and tests pass, and CI is green on Linux

## Progress

- `services/uispec/`: the shell's `status` and `source`, `not-reachable`, and `claims.py` (new) with `check_sources`, `route_parts` and `check_routes`. `services/planner/ui_claims.py` (new): the tracked files and UI files from the index, the search for routes, the `<differences>` block and the record. `ui-spec.md.j2` got the UI files, the last spec and the new rules, `planner.md.j2` the rules for the shell and for existing and changed screens.
- Settled where the ticket was silent: a screen with a wrong `from` or status doesn't also get `not-reachable`, nor do the screens behind it; a shell without text is `empty-shell`; routes are searched in the index, like the hash of the UI files; parameters are `:id`, `[id]`, `{id}`, `<id>`, `*` and `$id`; a spec in the format from before this ticket is not sent as the last spec; a stored spec that is used again repeats its differences until it is edited.
- Real check with Codex CLI 0.179.0 and `gpt-6-luna`, four runs on a clone of this repository.
  - A History page: both routes with real source files and one new screen reachable from Home, but only in the second answer. The first had a blank line under each heading, and the second called the shell `existing` while it added a link to it. The prompt got a rule for each, and both held in the later runs.
  - The waiting time on Home's cards: no new screen, Home `changed` with its real source files. The project page wasn't listed; the prompt now says to go through the routes one by one.
  - The History page again, with a renamed source file and a button's label changed: the new file name was there, but the differences were `[]` and the shell still had the old label. This wasn't a fair test of the label: only the text shown while the daemon is away had been renamed, not the button itself in `NewProjectButton.tsx`.
- Decisions 764 to 767.
- Three more runs with a prompt that asked for a claim by claim comparison were all wrong: a deleted file name and an old label copied from the last spec, four differences that weren't real, and `/p/:id` left out.
- Second part, facts from the code: `<previous_spec>` and `<differences>` are gone. The prompt gets `<earlier_decisions>` (ids, routes, assumptions, unbuilt screens) and `<routes_found>` (`services/planner/ui_routes.py`, new), the answer accounts for each route in `<routes>`, and `services/uispec/compare.py` (new) lists the changes between the two specs.
- Real check with the same model, each case twice, 7 runs with one retry, all six right: a re-plan after a renamed file and button, a re-plan after a renamed top bar button, and the waiting time on Home. In the second case the agent took the new label from a comment in `TopBar.tsx` and never opened the file with the button, so a label that only a deeper file has can still be wrong.
- Decisions 768 to 770; 767 is superseded.
