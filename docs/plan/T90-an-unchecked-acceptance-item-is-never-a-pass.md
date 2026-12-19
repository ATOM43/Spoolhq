### T90 · An unchecked acceptance item is never a pass

An item the acceptance authoring pass declined goes to the reviewer even when it is marked `gate:acceptance`, so no item counts as met without a case or a judge. *Depends on: — · 1.5 h*

- `gate_checked` (`services/gates/runner.py`) leaves out an item whose number is among the case file's declined items; today it takes the acceptance gate's overall result, which is `passed` however many items were declined.
- The run loop passes the declined item numbers in (`spool review` has no gate run, so every item already goes to the reviewer).
- The gate summary separates items with cases from declined ones, and never counts declined ones as passes (decision 660).
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), "A hole to close first" and proposal B.

Done when:

- [x] An item marked `gate:acceptance`, declined, with the remaining cases passing, reaches the reviewer and is not marked met by the gate <!-- check: gate:test -->
- [x] An item marked `gate:acceptance` and covered by a passing case keeps the gate's answer <!-- check: gate:test -->
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

## Progress

`gate_checked` takes the declined item numbers (read from the worktree's case file by `declined_items` in `runloop/acceptance.py`) and leaves those items out of its mapping, so `render_review_prompt` shows them with no gate marking and the reviewer judges them. The gate's command and excerpt now say "declined and left to the reviewer"; `spool` and the Gates panel print those strings, so no frontend change. Decision 660 (supersedes 592's wording). Left out of scope: the "no case covers it" plan problem in the drawer. With every item declined the command reads `acceptance cases: 0 items with cases, N declined and left to the reviewer`. Tests: `tests/services/review/test_declined_items.py` asserts T11 from the dogfood project (sim-dashboard-detailed-local) by item text: its one cased item (2) keeps the gate's answer, pass or fail; items 1, 3 and 4, declined, go to the reviewer unmarked in the rendered prompt; a declined item judged met with file evidence leaves the verdict `approved`. All five fail without the fix.

Dogfood check: the plan has 52 items in 11 tickets with case files, 35 declined; none carries a `check:` marker (written before decision 649), so no item changes outcome today. The fix matters once the plan is re-planned with `gate:acceptance` markers.
