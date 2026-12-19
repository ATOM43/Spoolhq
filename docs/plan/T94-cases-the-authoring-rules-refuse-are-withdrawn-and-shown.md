### T94 · Cases the authoring rules refuse are withdrawn and shown

A case on main that breaks a structural authoring rule is withdrawn by code for the run, its item goes to the reviewer, and the withdrawal shows in the drawer, the run's phase lines and the unattended summary. *Depends on: T90 · 3.5 h*

- One pure predicate in the gates package, `(case, ticket) → reason | None`, made of `check_answer`'s structural rules (ids the ticket doesn't fix, over-long lists, commands not allowed, `{{stepN.id}}` from a list route) plus, until T92 lands, an object inside an expected list. `check_answer` calls it too.
- `acceptance_gate` runs only the cases the predicate keeps and reports the rest as `withdrawn: <case>: <reason>`. An item whose every case is withdrawn is treated as declined, so T90 sends it to the reviewer.
- `prepare_cases` records an `acceptance.withdrawn` event and a phase line once per run, per file digest. The merge's `integrate` event lists the withdrawn cases. The unattended summary gets a "Decided while you were away" section.
- The case file is never rewritten, and a case that only failed at run time is never withdrawn.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §2, §4 and proposal C.

**Sequencing.** No project's plan may be regenerated with `check:` markers until T92, T93 and T94 have all landed: under decision 660 every declined `gate:acceptance` item then reaches the reviewer, and under decision 637 an item it cannot evidence blocks the ticket.

Interface:

- Event `acceptance.withdrawn` with `ticket`, `case`, `reason`, `items` and `user_edited`.
- Gate output line `withdrawn: <case>: <reason>`; the drawer marks the case `withdrawn` with its rule.

Done when:

- [ ] T11's case file as committed, without T92, withdraws case 1, runs case 2, and sends item 2 to the reviewer; no attempt is used <!-- check: gate:test -->
- [ ] A case file the user edited (not `written_by_spoolhq`) is treated the same way, and the event says the file was the user's <!-- check: gate:test -->
- [ ] A case that only failed at run time, with no structural rule broken, is never withdrawn <!-- check: gate:test -->
- [ ] The unattended summary lists each withdrawal with its ticket, case, rule and item <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->
