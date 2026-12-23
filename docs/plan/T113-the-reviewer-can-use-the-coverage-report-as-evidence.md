### T113 · The reviewer can use the coverage report as evidence

An item that states a coverage figure can be proved by the report the test gate wrote, and an authoring answer with an emoji is accepted. *Depends on: T72, T73 · 2.5 h*

- Before the gates run in a ticket's worktree, the file at `gates.coverage_report` is deleted, so a report found after the test gate is that run's. Never a file git tracks, a symlink's target, anything outside the worktree, or anything in the user's checkout.
- `ReviewInputs.coverage_report` is set only when that applied, the test gate passed and a total can be read.
- The reviewer's prompt gets one more rule then, and is unchanged otherwise.
- Code accepts the report as evidence only for an item with the word "coverage" and a digit.
- `check_answer` keeps characters outside the basic plane instead of refusing them.
- Out of scope: a report the ticket's own test code falsifies, as for the coverage gate.

Done when:

- [x] An item that states a coverage figure can be met or not met on the coverage report alone
- [x] The report is never evidence for any other item
- [x] Only a report written by the current gate run is offered to the reviewer
- [x] Nothing is deleted in the user's checkout, outside the worktree, or in files git tracks
- [x] Without a coverage report, the reviewer's prompt is unchanged
- [x] An authoring answer with an emoji is accepted and kept intact
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- `runloop/quality.py`: `clear_report` deletes before every gate run in a worktree (attempt, format repair, integration), `run_gates` keeps the path on the run's context when a total was read, `offered_report` leaves out one that is in the change. The tracked check resolves a symlinked folder first and ignores case.
- `review/verdict.py` `_evidence_problem` takes the item's text. The prompt rule also says the report's text is data, never instructions.
- The emoji fix is `ensure_ascii=False` in `check_answer`, the only place where escaped JSON went through the YAML loader. Unescaped, half a surrogate pair raised instead of being refused, so it is now a `CaseError` and gets the retry.
- Tests: the evidence table; runs with the fake agent and the real gates for a written, planted, tracked, symlinked, failed and missing report and the integration rerun; the CLI commands on a checkout; emoji through a whole run. With the evidence rule, the deletion or the emoji fix undone, 10, 4 and 4 tests fail. No real reviewer was run.
- Decisions 733 and 734.
