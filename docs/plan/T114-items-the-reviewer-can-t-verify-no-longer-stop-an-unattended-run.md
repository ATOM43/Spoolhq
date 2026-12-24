### T114 · Items the reviewer can't verify no longer stop an unattended run

An item that points at the spec blocked a finished ticket on every try: the reviewer never saw the spec, and the resolver could not start with Codex. *Depends on: T72, T79, T95, T113 · 4 h*

- The resolver's folder is made under the SpoolHQ home and removed after, also on failure. Codex's refusal of temp folders stays.
- The reviewer and the resolver get the project's spec, capped at 30,000 characters. It says what an item means and is never evidence. Without a spec the prompts are unchanged.
- The resolver may edit an item that only points at the spec to state the spec's values, copied and never invented.
- `unverified_items` in `run.unattended_allow`, off by default: a ticket with only unverified items left goes on to the merge and is marked. The settings page has the toggle, with the confirmation of the other waivers.
- The planner is told to write values out instead of pointing at the spec.
- A gate that wasn't checked is never shown as failed.

Done when:

- [x] The resolver starts with the real Codex CLI
- [x] The reviewer and the resolver see the project's spec
- [x] With `unverified_items` allowed, a ticket with only unverified items left merges unattended and is marked
- [x] A failed gate, a "not met" item or a scope finding is never waived
- [x] Without the setting, nothing changes
- [x] The planner is told to write values out instead of pointing at the spec
- [x] A gate that wasn't checked is never shown as failed
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- `runloop/unverified.py`: `waivable` (pure) decides from the review's results; `unverified_items` finds the items again from the stored review of an `approved` attempt, for the merge policy, the summary, `spool runs show`, the API and the drawer. `after_rejection` moved from `machine.py` to `failures.py` for room.
- `ItemVerdict.said` keeps what the reviewer answered before code downgraded it, so a downgraded `not_met` is told from a downgraded `met`.
- If the permission is taken back while the ticket waits, `unverified_items` holds it for a person like any other rule.
- An item a gate proved counts as `met` for the "at least one" condition.
- `spec_text` (`services/projects`) and `spec_block` (`services/context`) are shared by the run loop, the resolver and `spool review`.
- The same "not passed is failed" mistake was in the pull request body's gate table, and in the drawer's review line for a review with only unverified items. Both fixed.
- One real request with Codex 0.179.0 (`gpt-6-luna`), in a folder made by `empty_repository` with the resolver's policy: it started, answered `OK`, and the folder was gone afterwards. Everything else was tested with fakes: no real reviewer, resolver or planner run.
- Decisions 738, 739 and 740.
