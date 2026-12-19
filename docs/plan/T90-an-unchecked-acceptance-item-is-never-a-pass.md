### T90 · An unchecked acceptance item is never a pass

An item the acceptance authoring pass declined goes to the reviewer even when it is marked `gate:acceptance`, so no item counts as met without a case or a judge. *Depends on: — · 1.5 h*

- `gate_checked` (`services/gates/runner.py`) leaves out an item whose number is among the case file's declined items; today it takes the acceptance gate's overall result, which is `passed` however many items were declined.
- The run loop passes the declined item numbers in (`spool review` has no gate run, so every item already goes to the reviewer).
- The gate summary separates items with cases from declined ones, and never counts declined ones as passes (decision 660).
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), "A hole to close first" and proposal B.

Done when:

- [x] An item marked `gate:acceptance`, declined, with the remaining cases passing, reaches the reviewer and is not marked met by the gate <!-- check: gate:test -->
- [x] An item marked `gate:acceptance` and covered by a passing case keeps the gate's answer <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

## Progress

`gate_checked` takes the declined item numbers (read from the worktree's case file by `declined_items` in `runloop/acceptance.py`) and leaves those items out of its mapping, so `render_review_prompt` shows them with no gate marking and the reviewer judges them. The gate's command and excerpt now say "declined and left to the reviewer"; `spool` and the Gates panel print those strings, so no frontend change. Decision 660 (supersedes 592's wording). Left out of scope: the "no case covers it" plan problem in the drawer. Tests: `tests/services/review/test_declined_items.py` (T11 by name: items 1 and 3 keep the gate, 2, 4 and 5 go to the reviewer).
