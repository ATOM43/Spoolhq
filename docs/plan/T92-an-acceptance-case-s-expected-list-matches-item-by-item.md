### T92 · An acceptance case's expected list matches item by item

An expected `json` list matches a list of the same length whose items each match in turn, objects by the fields they name, so a case like T11's says what its item says. *Depends on: T70 · 2 h*

- `subset_mismatch` (`services/gates/acceptance.py`) is the one rule, with no modes: lists match by length and position, each item by the same rule; objects by the keys they name, others ignored; scalars and `null` by value and type (`1` is neither `"1"` nor `1.0`; an expected `null` needs the key present). No order-insensitive matching.
- A mismatch names the path to the first difference and both values (`$[1].status: expected "Open", got "Resolved"`, `$: expected 3 items, got 2: [...]`); a quoted value is cut at 400 characters and marked as truncated.
- The authoring prompt says an object names only the fields its item is about, a list has the length the item states, and a route with no defined order asserts no list.
- `docs/gates.md`'s matching sentence and a new decision say lists now match item by item, and why.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §6 and proposal A.

Done when:

- [x] `[{status: Open} ×3]` matches three full demand rows that are each `Open`, and fails on two rows or on one `Resolved` row <!-- check: gate:test -->
- [x] Every existing acceptance test passes, the dogfood project's committed cases still match, scalars compare by type, and `true` still never equals `1` <!-- check: gate:test -->
- [x] A length mismatch reports both lengths, and an item mismatch reports its path and both values <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

## Progress

`subset_mismatch` now recurses into equal-length lists by index and compares scalars by type (`type(a) is type(b)`), one function, no options. Failures quote values through `_brief`, capped at `OUTPUT_CHARS` (400) and marked `… (truncated, N characters)`. The authoring prompt drops "Lists must match exactly" and says to name only the item's fields, to give a list the stated length, and not to assert a list for an unordered route. Decision 664.

Tests: `tests/services/gates/test_acceptance_matching.py` (the rule, both directions, diagnostics, and the dogfood project's nine committed cases, copied to `tests/fixtures/dogfood_cases/`); `test_acceptance.py` runs the dogfood T11 file against a stub (`fake_app.py`'s `/api/demands`) whose rows carry ids and more: both cases pass, and a four-row expectation fails naming both lengths. 16 of the new and changed tests fail on the old matcher.

Dogfood check, against the real app in a scratch clone: T05, T06, T07 and T10's seven cases pass under both matchers, so none of the nine changes outcome except T11's `?status=Open` case. Against T11's last attempt (`spool: T11 attempt 8`) on a fresh database, both T11 cases pass. They failed on every run because the old matcher refused full rows. They would still have failed from run 2 on: the gate reuses the worktree's `backend/app.db`, which holds 60 demands from the 10 gate runs, so the Open filter returned 63 rows. The app's state is not reset between gate runs. That needs its own ticket.

Known looseness: `json: {}` and `[{}]` are accepted and assert only a type (and a length). The smallest fix would be for authoring to refuse an empty object anywhere in an expectation. It is not made here.
