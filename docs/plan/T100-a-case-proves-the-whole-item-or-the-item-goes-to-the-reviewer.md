### T100 · A case proves the whole item, or the item goes to the reviewer

A "Done when" item is gate-checked only when its acceptance cases together prove every assertion it makes; otherwise it goes to the reviewer, told what the gate proved and what is left. *Depends on: T99 · 3 h*

- The case file gives each item its `assertions`: short strings, each one thing the item claims, a decomposition by the authoring pass that says what the item says and nothing more. The file still round-trips byte for byte.
- Each case declares `asserts`, a non-empty list of indexes into its item's assertions. Out of range, a duplicate or an empty list is a validation error naming the case.
- Code takes the union over an item's cases, inside the existing `gate_checked`: every assertion covered → gate-checked; otherwise an ordinary reviewer item whose context names the proved assertions, their cases and the rest. Code never reads an item's or a case's text to judge cover. Declined items (T90) and a failing acceptance gate are unchanged.
- An item with cases and no `assertions` (an older plan) is partly covered; old case files are not rewritten.
- The reviewer judges only what is left, with evidence from a changed file (635).
- The authoring prompt explains decomposition, says partial cover is useful, and says claiming an assertion a case does not check is the worst outcome.
- Re-score both dogfood plans with the authoring pass.
- Out of scope: withdrawing refused cases (T94), the resolver (T95), the matcher, `select`, T96's data directory, the declined-item rule, the verdict computation, decision 637's blocking.

Done when:

- [x] Each item carries `assertions` and each case declares `asserts`, with validation for out-of-range, duplicate and empty
- [x] An item is gate-checked only when its cases cover every assertion
- [x] A partly covered item reaches the reviewer naming what the gate proved and what remains
- [x] Items with cases but no `assertions` are treated as partly covered, and old files are not rewritten
- [x] T15 item 3 is asserted by name as partly covered
- [x] The authoring prompt explains decomposition and says a false full-cover claim is the worst outcome
- [x] Both dogfood plans are re-scored, including how many items lose gate-checked status
- [x] Plan.md, the T100 file and the totals are updated, with T100 before T94
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-23.** The case file has `items` (`item`, `assertions`) and each case `asserts`, counted from 1 and validated in `CaseFile` (698). `gate_checked` takes the assertions, unions the indexes and returns a `partial` `GateCheck` with each assertion and its cases when any is unproved (699); an old file's items are `partial` with no assertions (700). The review side treats a partial check as an ordinary item: the prompt lists what the gate proved, by which case, and what is left, and the item's reason carries the gate's part, so the Review tab shows it with no API change. An item marked `gate:acceptance` that no case checks no longer passes on other items' cases (701).

Re-score, with the real authoring pass on each project's own planner (Codex; `gpt-6.3-astra` for `sim-dashboard-detailed-local`, `gpt-6-luna` for `sim-dashboard`), final prompt, both repositories as they are now (work already merged), nothing written to them:

| Plan | Full | Partial | Declined | Cased items losing gate-checked status (old files) |
| --- | --- | --- | --- | --- |
| `sim-dashboard-detailed-local` | 13 | 1 (T09 item 1) | 61 | 8 of 8: T05 2, T06 1 and 3, T07 3, T10 3, T11 2, T15 1 and 3 |
| `sim-dashboard` | 0 | 0 | 22 | 0 (no case files) |

False full claims, judged by hand: the first prompt gave 2 of 14, both `sim-dashboard` T10, claimed with `just test` printing `passed`. The prompt now rules that out (702): 0 of 15 and 0 of 13 in the two later passes, and 0 in four more tries at T10. The second pass also refused `sim-dashboard` T01, which had an item both cased and declined; the prompt says not to, and the last pass had no error. The real pass splits T15 item 3 into the two assertions the test names, but declines the item instead of writing the `Bracket` case.

An item can still be met on evidence that does not cover it: a decomposition that leaves out a part of the item, or a case that claims an assertion it does not check (code only counts); an item that names a gate command beside other claims ("`just test` passes and …") or is marked `gate:<name>` for a gate other than acceptance takes that gate's result whole; and the reviewer's `met` is checked for a changed file and a location, not for what they show. No new dependencies.
