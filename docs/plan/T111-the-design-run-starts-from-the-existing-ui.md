### T111 · The design run starts from the existing UI

In a repo that already has a UI, the design run describes what is there first, so new screens join it instead of replacing it. *Depends on: T103 · 3 h*

- The design run lists the current screens, with their routes and source files, before it adds or changes any.
- A re-plan compares the old spec with the code.

Done when:

- [x] In a repo with a UI, the current screens are listed with their real routes and source files
- [x] A source file that doesn't exist is an error
- [x] A new screen names the screen that leads to it
- [x] A UI fix gives no new screens
- [ ] A re-plan lists where the old spec and the code differ
- [ ] Lint and tests pass, and CI is green on Linux

## Progress

- `services/uispec/`: the shell's `status` and `source`, `not-reachable`, and `claims.py` (new) with `check_sources`, `route_parts` and `check_routes`. `services/planner/ui_claims.py` (new): the tracked files and UI files from the index, the search for routes, the `<differences>` block and the record. `ui-spec.md.j2` got the UI files, the last spec and the new rules, `planner.md.j2` the rules for the shell and for existing and changed screens.
- Settled where the ticket was silent: a screen with a wrong `from` or status doesn't also get `not-reachable`, nor do the screens behind it; a shell without text is `empty-shell`; routes are searched in the index, like the hash of the UI files; parameters are `:id`, `[id]`, `{id}`, `<id>`, `*` and `$id`; a spec in the format from before this ticket is not sent as the last spec; a stored spec that is used again repeats its differences until it is edited.
- Real check with Codex CLI 0.179.0 and `gpt-6-luna`, four runs on a clone of this repository.
  - A History page: both routes with real source files and one new screen reachable from Home, but only in the second answer. The first had a blank line under each heading, and the second called the shell `existing` while it added a link to it. The prompt got a rule for each, and both held in the later runs.
  - The waiting time on Home's cards: no new screen, Home `changed` with its real source files. The project page wasn't listed; the prompt now says to go through the routes one by one.
  - The History page again, with a renamed source file and a button's label changed: the new file name was there, but the differences were `[]` and the shell still had the old label, although the agent had read the file. The prompt now asks to compare claim by claim. **That last wording has not been run with a model**, so the item above stays open.
- Decisions 764 to 767.
