### T37 · Ticket drawer and actions

Act on one ticket: edit it, run it, unblock it or approve it. *Depends on: T21 · 2.5 h*

- The drawer's primary action by status (spec section 7 table); "Why it needs you", Attempts and Git sections.
- Editing when Draft, Ready or Blocked, with the ETag and a "Changed on disk · Reload · Keep mine" bar.
- One note-to-agent dialog, shared by Unblock and Request changes.
- **Approve and merge** through a confirm in local mode; the PR link in GitHub mode.

Done when:

- [ ] Edits round-trip to the ticket files and survive a reload
- [ ] Each status shows its one primary action, and every disabled action says why
