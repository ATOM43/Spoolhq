### T24 · Tracker adapter and ClickUp

Tickets mirrored to ClickUp; local files stay the source of truth. *Depends on: T05, T14 · 3 h*

- `TrackerAdapter` interface: `push_ticket`, `update_status`, `comment`, `link_pr`.
- ClickUp: project → list, ticket → task with the ticket id in a custom field; status mapping in `project.yaml`.
- One-way sync; the stored `tracker_ref` makes every push idempotent.
- After each run, a comment with the outcome, cost and PR link. A dry-run mode prints what would change.

Done when:

- [ ] Pushing the same plan twice creates no duplicate tasks
- [ ] A ClickUp outage marks sync as failed without stopping the run loop
