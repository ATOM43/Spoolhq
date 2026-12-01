### T24 · Tracker adapter and ClickUp

Tickets mirrored to ClickUp; local files stay the source of truth. *Depends on: T05, T14 · 3 h*

- `TrackerAdapter` interface: `push_ticket`, `update_status`, `comment`, `link_pr`.
- ClickUp: project → list, ticket → task with the ticket id in a custom field; status mapping in `project.yaml`.
- One-way sync; the stored `tracker_ref` makes every push idempotent.
- After each run, a comment with the outcome, cost and PR link. A dry-run mode prints what would change.

Done when:

- [ ] Pushing the same plan twice creates no duplicate tasks
- [ ] A ClickUp outage marks sync as failed without stopping the run loop

## Progress

## T24 · Tracker adapter and ClickUp

- Plan (own commit): T23 is now Bundled daemon (2 h: PyInstaller sidecar, no dev tools, refuses the fake runner, smoke test per OS); new T49 · Background running and tray (Phase 4, 1.5 h, depends on T23) and T50 · Installers (Phase 4, 2 h, depends on T49; release tags only, signing later); T26 depends on T50 and T25; 49 tickets, 109 h; critical path … → T40 → T23 → T49 → T50 → T26 (46.5 h).
- ClickUp API v2 checked 2026-11-21: `markdown_content` (not `markdown_description`), `notify_all` required on comments, 100 tasks per page with `last_page`, `X-RateLimit-Reset` as a Unix time.
- Interface (`services/tracker/base.py`): `TrackerAdapter` (`push_ticket`, `update_status`, `comment`, `link_pr`, `close`), `TrackerError` with fixed messages and `retry_after`; `registry.py` picks the adapter by `tracker.kind`.
- `project.yaml`: `tracker.status_map` (one field per ticket status, defaults `to do`/`in progress`/`complete`, case-insensitive) and `tracker.comment_on_runs` (default on).
- Outbox (`services/runs/outbox.py`, schema 9: `tracker_outbox`, `tracker_tickets`, `tracker_sync`): the sync thread (`services/tracker/sync.py`, every 5 s, started once a project has a tracker block) queues a push when a ticket is new or its title or body changed, a status update when only its status did, and a comment per finished run and per PR keyed by run id; sends one action at a time; retries 5 s doubling to 10 min; the 5th failure marks the action and the project `failed` and records `tracker.failed`; a 429 pauses the project until `X-RateLimit-Reset`; a success clears the state. The run loop has no tracker code.
- ClickUp adapter (`services/tracker/clickup.py`): `api.clickup.com` only, no redirects, 10 s timeout, ids checked before use; reads the list's statuses before the first write ("ClickUp list has no status '<x>'; set tracker.status_map.<status>"); adopts a `T04 · ` task before creating one (list read once per adapter); the new id goes to `tracker_ref` under the ticket locks through the store.
- API and CLI: `GET /api/projects/{project}/tracker`, `POST …/tracker/push` (TS client regenerated); `spool tracker status`, `spool tracker push [--dry-run]` (local, no daemon, no request).
- Live: no `SPOOLHQ_CLICKUP_TEST_LIST` or ClickUp token set, so run against the fake ClickUp: a fresh 2-ticket project in the daemon app (dev fake runner) pushed twice through `POST …/tracker/push` held 2 tasks (2 creates, then 2 updates), state `ok`.
- Tests: the contract suite for the ClickUp adapter and an in-memory adapter; adapter rules (fixed host and header, missing status, case, failures, redirect, 429 wait, paging, bad ids); sync (two pushes no duplicates, crash before the ref adopts, status map, coalescing, outage with 500s and timeouts failing then recovering, 429, run comments once across a restart and without scope text, PR link, baseline, comments off, no tracker block, missing token, deleted and invalid tickets, the token in no log, event, status or file); a run merging while ClickUp hangs; the routes; the CLI and the dry run changing no file, row or request; settings validation; schema 9.
- Docs: new `tracker.md`; `project-yaml.md`, `api.md`, `runs.md`; DECISIONS 432–442.
