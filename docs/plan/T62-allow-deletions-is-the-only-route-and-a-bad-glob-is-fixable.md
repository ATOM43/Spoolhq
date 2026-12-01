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
