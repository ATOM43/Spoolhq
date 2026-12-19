### T95 · The automatic block resolver

In an unattended run, a ticket blocked by an acceptance case or a "Done when" item is resolved by editing only those, with every change recorded, reversible, and flagged to the user on their return. *Depends on: T92, T90, T93 · 4 h*

- Runs only when the project's unattended setting (`run.unattended`, T76, T80) is on. In attended mode a block stays a block.
- It may edit the ticket's acceptance cases and its "Done when" items, and nothing else. Code refuses, before writing, any change to a gate, a threshold, a command, a project setting, the reviewer's verdict or the ticket's scope (`allow_deletions` included).
- Every change is recorded: an event holding the ticket, the file, the text before and after, and why. Every change is reversible: undoing it restores the recorded text exactly.
- Every change is flagged to the user on their return: the unattended summary lists it under "Changed while you were away", and the ticket shows it in Needs you and the drawer until the user keeps or undoes it.
- These four constraints were decided by the user. [automatic-block-resolution.md](../design/automatic-block-resolution.md) argues against rewriting cases or items automatically (§2, §3); T90 must land first so an edited case can't turn an unchecked item into a pass.

Interface:

- Event `block.resolved` with `ticket`, `file`, `before`, `after`, `reason`; event `block.resolution_undone` when undone.
- `spool tickets resolutions <ticket>` lists a ticket's changes; `spool tickets resolutions undo <event>` restores one.

Done when:

- [ ] With `run.unattended` off, a blocked ticket is never edited and stays blocked <!-- check: gate:test -->
- [ ] With `run.unattended` on, a ticket blocked by an acceptance case or a "Done when" item is edited, unblocked, and the change is recorded with its before and after text <!-- check: gate:test -->
- [ ] An attempted change to a gate, threshold, command, setting, the reviewer's verdict or the ticket's scope is refused and the ticket stays blocked <!-- check: gate:test -->
- [ ] Undoing a recorded change restores the file byte for byte and records the undo <!-- check: gate:test -->
- [ ] The unattended summary and Needs you list every change made while the user was away <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->
