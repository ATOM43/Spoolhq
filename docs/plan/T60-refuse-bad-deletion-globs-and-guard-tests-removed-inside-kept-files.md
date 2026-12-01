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
