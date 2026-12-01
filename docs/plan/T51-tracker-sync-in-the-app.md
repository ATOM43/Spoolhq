### T51 · Tracker sync in the app

Show tracker sync in the app, so a failed sync is never silent. *Depends on: T24, T33 · 1.5 h*

- Daemon: `POST …/tracker/retry` re-queues the project's failed actions and clears the failed state (200 and nothing done when none failed); the sync worker also starts when a project's settings are saved with a `tracker` block, so adding a tracker needs no restart; `last_error` is a fixed message built by code, never a response body or the token.
- Project header: only with a tracker, a sync line next to the remote, as icon + label: "ClickUp · synced 2 min ago" (absolute time on hover), "ClickUp · syncing · 3 pending", or "ClickUp · sync failed" in red with the error in the tooltip and **Retry**; a small **Push now**, disabled with a reason while syncing.
- Home: a failed sync is a Needs-you card ("ClickUp sync failed", the project, the error, the age, **Retry**) that goes away once sync is ok.
- Sync runs outside ticket runs, so the app refetches the tracker state every 15 s, only for on-screen projects with a tracker, and right after Push now or Retry.

Done when:

- [ ] Plan.md lists T51, with consistent table, totals and critical path
- [ ] The project header shows the sync state, and a failed sync shows its error with Retry
- [ ] A failed sync appears as a Needs-you card on Home
- [ ] Adding a tracker to a project's settings starts sync without a restart
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
