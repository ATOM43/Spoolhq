### T116 · The ticket shows who stepped in, and what they said

A ticket that was blocked, changed by the resolver or merged past a rule looked like any other once it was done. *Depends on: T95, T114 · 4 h*

- `marks` in the ticket list: `resolver`, `unverified`, `unblocked`, `review_fixed`, from a fixed number of queries. At most two chips, then `+n`.
- `history` on the ticket detail, over all runs: gate failures, rejections, blocks, the resolver, unblocks, waived rules, withdrawn cases, pauses and the merge. Worked out from the run log, never stored.
- A "What happened" section in the drawer, in place of the resolver's and the unverified items' own lines.
- Left for a follow-up, since the change passed its size limit: a line above the Run tab's transcript when the resolver acted before the attempt in view, and the history in `spool tickets show`.
- Display only: nothing changes in how tickets run, block or merge.

Done when:

- [x] The list shows when the resolver, the reviewer, you or a waiver played a part
- [x] The open ticket shows every block, who cleared it and the exact message
- [x] A rule that was skipped to merge is named, with the setting that allowed it
- [x] Nothing is shown twice in the drawer
- [x] Old tickets show their history too
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- `runloop/history.py` (new) builds the history; `ticket_events` in `runs/history.py` reads only the events it needs, and `runs/totals.py` works out the marks in one query.
- After a successful resolution the run never gets the status `blocked`, so that block comes from the resolver's own phase line. A block the resolver left as it was is recorded twice in the log and listed once.
- A decision of the merge policy can be made more than once in a run; only the last one's waived rules are listed. `unverified_items` is also listed when a person still had to decide the merge: the setting already let those items past the review, and the drawer has no other place for their reasons.
- An attempt whose reviewer stopped early has the status `changes_requested` too. It is neither a rejection in the history nor a `review_fixed` mark.
- `unverified_items` no longer raises on a `review.json` whose items lack fields.
- Checked on a copy of a real workspace: T18, T21 and T22, from before this ticket, have their history. The app itself was not opened.
- Decision 743.
