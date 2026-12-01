### T56 · test_guard honours a ticket's declared deletions

A ticket can declare `allow_deletions` (a list of anchored path globs in its frontmatter), and test_guard permits exactly those deletions. *Depends on: — · 2.5 h*

- Over-broad globs (`*`, `**`, no folder, a wildcard first folder) are refused at save time with a field-level error; a glob matching no tracked file is a warning.
- The guard's message names the field; nothing else (setting or prose) can authorise a deletion.
- The planner emits the globs for scopes that remove files; the ticket drawer lists them under Scope.
- Install before the first implement also re-runs when the project's lockfiles change (the stamp holds their hash).

Done when:

- [ ] Declared deletions pass the guard
- [ ] Undeclared deletions still fail, with a message naming the field
- [ ] Over-broad globs are refused with a field-level error
- [ ] A ticket file without the field round-trips byte-identically
- [ ] A changed lockfile makes install run again; an unchanged one still skips it
