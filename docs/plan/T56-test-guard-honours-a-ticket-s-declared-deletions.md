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

## Progress

## T56 · test_guard honours a ticket's declared deletions

- CI first: main's T59 runs (Lint, Daemon tests, Frontend tests) were green; nothing to fix.
- Plan: T56 at 2.5 h (was 2), its entry matching what was built; 58 tickets, 127 h; critical path unchanged. T25 and T53 untouched.
- Tickets: `allow_deletions` in the frontmatter (default `[]`, never written when empty, so files without it round-trip byte for byte); each glob must contain a `/`, start with a literal folder and have no empty, `.` or `..` part, so `*`, `**`, `*.py`, `test_*.py` and `**/tests/x.py` are refused as a `validation_error` on the field (`TicketMeta`, `NewTicket`, the planner's models). A glob matching no tracked file is a save-time warning (`TicketView.warnings` after POST, PUT and batch).
- Gates: a deleted test file matching a glob passes the test guard (`core/globs.py`: part-by-part matching, `*` within one folder, `**` across); every other deletion fails with `Deleted test file …; add it to the ticket's allow_deletions if this removal is intended`. Removed tests and markers still need "Done when".
- Planner: both prompts tell it to emit anchored globs when a scope removes test files; plans validate them like other fields, drafts get a `broad_glob` problem.
- Desktop: the drawer's Scope section lists declared deletions; a draft's globs are carried into Save all (left out when they had a problem).
- Run loop: the install stamp is the command plus a SHA-256 of the tracked lockfiles (`projects.LOCKFILES` by name, any depth), so an attempt that changes a lockfile gets install again before the next one; no lockfile stamps the bare command, as before.
- Tests: guard pass, undeclared deletion with the message, no field as before; each refused glob, accepted globs, the warning, the round trip; the API's field errors and warnings; planned and drafted tickets with globs; glob matching; changed and unchanged lockfiles through the loop, and the stamp without one.
- Docs: `ticket-format.md`, `gates.md`, `api.md`, `planner.md`, `run-loop.md`; DECISIONS 493–495.
