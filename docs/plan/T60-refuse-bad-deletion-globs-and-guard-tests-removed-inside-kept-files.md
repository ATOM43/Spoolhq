### T60 · Refuse bad deletion globs, and guard tests removed inside kept files

A planner draft with a bad `allow_deletions` glob can't be saved instead of losing the field, and the test guard also catches tests removed or skipped inside a test file the ticket keeps. *Depends on: — · 3.5 h*

- A named test proves a ticket file round-trips byte-identically with and without `allow_deletions`.
- A `broad_glob` problem on a draft blocks saving it, on its item and field; the globs are never dropped. The bad-phase behaviour is unchanged.
- In kept Python test files, the guard counts `test_` functions (module level and in classes, `async` too) with `ast` and blocks a drop; a rename passes. Added skip markers (`pytest.mark.skip`, `skipif`, `xfail`, module-level `pytest.skip(…)`, `unittest.skip`, `unittest.expectedFailure`) block; ones already in the base don't.
- In JS and TS test files, added `.skip(` and `.only(` block (a textual heuristic).
- A file matching the ticket's `allow_deletions` is exempt from all of it.

Done when:

- [ ] A ticket file with and without `allow_deletions` round-trips byte-identically, proven by a named test
- [ ] A draft with an invalid glob refuses to save with its problem shown, and never loses the field silently
- [ ] A kept Python test file that loses a test function blocks, with both counts in the message
- [ ] A renamed test does not block
- [ ] Each listed Python skip marker blocks when added, and does not block when pre-existing
- [ ] `.skip(` and `.only(` added in a JS or TS test file block
- [ ] A file covered by `allow_deletions` is exempt from all of it

## Progress

## T60 · Refuse bad deletion globs, and guard tests removed inside kept files

- CI first: main's T56 runs (Lint, Daemon tests, Frontend tests, Package) were green; nothing to fix.
- Plan: T60 added (Phase 5, 3.5 h, no dependencies); 59 tickets, 130.5 h; critical path unchanged. T25 and T53 untouched.
- Round trip: the file without `allow_deletions` was already tested (`test_a_ticket_without_the_field_round_trips_byte_identically`); added `test_a_ticket_with_the_field_round_trips_byte_identically` (flow and block lists, a comment and a quoted item). Both byte-identical; nothing was broken.
- Drafts: a `broad_glob` problem keeps the planner's globs and blocks Save / Save all on the draft's form line ("Fix 1 problem first"); it was a "Left out" note and the globs were dropped. A single draft saved through Add ticket's create now sends its globs (they were always dropped there). The batch route already refused bad globs on `tickets.<n>.allow_deletions` with nothing written; now tested. The bad-phase behaviour is unchanged (decision 497).
- Gates: for a kept Python test file that parses before and after, `ast` counts `test_` functions (module level and classes, `async` too; a drop fails with both counts and the names no longer found, a rename passes) and skip markers by label (`pytest.mark.skip`/`skipif`/`xfail`, `pytest.skip(`, `unittest.skip`/`skipIf`/`skipUnless`/`expectedFailure`, `mark.skip` imported, bare decorators; more after than before fails, a moved one passes). JS/TS, new files and Python that doesn't parse keep the textual check (now also `unittest.expectedFailure`, `skipif` reported as itself). A file matching `allow_deletions` is exempt from all of it. Every message ends with the `allow_deletions` hint.
- Tests: the two round trips, the batch refusal and a valid batch; the drawer keeping a bad glob and blocking Save, and a single draft sending its globs; the guard's count drop, rename, async and class removals, each marker, imported and module-wide markers, pre-existing and moved markers, JS `it.skip(`/`test.only(`/`describe.skip(`, the exemption, no test file changed, and a file that stops parsing.
- Docs: `gates.md`, `ticket-format.md`, `planner.md`; DECISIONS 496–499.
