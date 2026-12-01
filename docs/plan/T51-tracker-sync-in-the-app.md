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

## Progress

## T51 · Tracker sync in the app

- Plan (own commit): T51 · Tracker sync in the app (Phase 4, 1.5 h, depends on T24 and T33); T23 also depends on T51; 50 tickets, 110.5 h; critical path unchanged (46.5 h).
- CI first: main's latest runs (T48 follow-ups) were green; nothing to fix.
- Daemon: `POST …/tracker/retry` (`TrackerSync.retry`, `outbox.retry_failed`) re-queues failed actions with failures reset, keeping the coalescing rules, and clears the failed state; 200 `{"queued": 0}` when nothing failed, 409 without a tracker block. The sync thread also starts on `PUT …/settings` with a `tracker` block and on `GET …/tracker` for a project with one (a block added by hand). `last_error` was already only fixed messages; now tested against a body carrying HTML and the token. `tracker_sync.failed_at` (schema 10) and `failed_at` in `TrackerView`; TS client regenerated.
- Desktop: `entities/tracker` (`trackerQuery` polled every 15 s only while its answer has a `kind`, `useTrackerAction` for push and retry, `trackerLabel`); the project header's `TrackerLine` ("ClickUp · synced 2 min ago" with the absolute time on hover, "ClickUp · syncing · 3 pending", red "ClickUp · sync failed" with the error in a CSS-only tooltip and **Retry**; **Push now** a `ReasonButton` disabled while syncing); Home's Needs-you card "ClickUp sync failed" (project, error, age from `failed_at`, **Retry**).
- Tests: daemon (retry re-queues and clears, a covered failed push dropped; retry with none changes nothing; the route's 200, 409 and 401; saving settings with a new tracker block starts the thread and the next look syncs; a hand-added block starts it on the next state read; `last_error` holds neither body nor token; `failed_at`; schema 10); Vitest (no line without a tracker, each state's label and icon, the failed tooltip as inert text, Retry and Push now routes and refetch, Push now disabled while syncing, the Home card appearing and leaving after Retry, polling only projects with a tracker and stopping on unmount).
- Docs: `tracker.md` (In the app, Retry, starting without a restart), `api.md`; DECISIONS 446–449.
