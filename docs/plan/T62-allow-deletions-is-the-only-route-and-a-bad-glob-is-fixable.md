### T62 · allow_deletions is the only route, and a bad glob is fixable

A ticket's `Done when` text no longer exempts test deletions, so `allow_deletions` is the only route, and a draft's bad glob can be corrected in the form instead of discarding the draft. *Depends on: — · 2 h*

- The test guard drops the `Done when` exemption: a file or test named in a `Done when` item no longer exempts a deleted file, a removed test or an added skip marker. What counts as a test file, the glob rules, the counting and the marker list are unchanged.
- When a blocked removal is named in the ticket's `Done when`, the message says it looks intended and must be declared in `allow_deletions`.
- The repository's own ticket files and templates are searched for `Done when` items that relied on the exemption, and reported without being edited.
- The draft form gains an `allow_deletions` control: add, edit and remove entries, with each entry's validation problem shown against it, and the disabled Save still saying why.
- Docs for the quality gates and the ticket format, decision entries and a progress entry.

Done when:

- [ ] A `Done when` item no longer exempts any deletion or skip marker
- [ ] The blocking message for a `Done when`-named file points at `allow_deletions`
- [ ] Every T56 and T60 behaviour is unchanged, proven by existing tests
- [ ] The draft form can add, edit and remove `allow_deletions` entries
- [ ] An invalid entry shows its problem against that entry and can be corrected in place
- [ ] `Plan.md`'s T62 entry matches what was built, and no other ticket's file or row changed
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

## T62 · allow_deletions is the only route, and a bad glob is fixable

- CI first: main's T61 runs (Lint, Frontend tests, Package, Rust) were green; nothing to fix.
- Plan: T62's placeholder replaced by its real entry (2 h, no dependencies), file renamed to `T62-allow-deletions-is-the-only-route-and-a-bad-glob-is-fixable.md` and its row relinked; totals, critical path and roadmap unchanged.
- Gates: the test guard's "Done when" exemption is gone; a deleted test file, a removed test and an added skip or focus marker pass only under an `allow_deletions` glob. When `Done when` names the file or test, the message says the removal looks intended and must be declared in `allow_deletions`; every other message is unchanged.
- Blast radius: no ticket file, test fixture or template in this repository has a `Done when` item that relied on the exemption.
- Desktop: a drafted ticket's form has a "Test files it may delete" control (`DeletionGlobs`): add, edit and remove globs, each one's problem shown under it as it is typed (`globProblem`, mirroring the daemon's `glob_problem`) and counted on Save and the draft's tab; correcting or removing the entry clears it.
- Tests: `Done when` naming a deleted file, a removed Python or JS test or a skipped test now fails, with the pointing message; the named file declared in `allow_deletions` passes; an unrelated item keeps the plain hint. T56 and T60 guard tests unchanged. Vitest: `globProblem` per rule; a glob added in the form is saved; a bad one shows on its entry and blocks Save until corrected in place; removing it clears it; a split draft's tab and Save all.
- Docs: `gates.md`, `ticket-format.md`; DECISIONS 502–504.
