### T40 · Past runs and replay

Look back at any earlier attempt. *Depends on: T39 · 2 h*

- The **Past runs** table (ticket, attempt, outcome, duration, usage, finished), paged.
- A row opens the run layout in replay mode with the banner "Viewing attempt 2 · finished 14:02 · Blocked" and no controls.
- `?attempt=N` for a finished attempt opens its replay; past events load only when opened.

Done when:

- [ ] A past run opens in replay with the same layout and no controls
- [ ] A drawer attempt link opens that attempt's replay

## Progress

## T40 · Past runs and replay

- Inventory: a run-list item had the ticket, status, reason and times; it lacked the attempt count, usage and backend. Added `attempts`, `last_attempt`, `backend`, `tokens`, `cost_micro_usd` (`RunRow`, one grouped query per page) and `kind=ticket|plan`; `GET …/events` gained `total`. TS client regenerated.
- Desktop: `widgets/run-history` (Ticket, Title, Attempts, Outcome as icon + label, Duration, Usage, Finished; 50 a page with **Load more**; skeleton rows, "No runs yet", **Retry**; refreshed by the run events, no polling) under the last-run summary. `widgets/run-view` `Replay`: the live layout (shared `RunLayout`) with a grey banner "Viewing attempt 2 of 4 · finished 14:02 · Blocked", **Previous / Next attempt**, **Show current run** or **Back to past runs**, final step states, the attempt's Gates, Review and Diff, no run controls and no live stream; events page in behind "Loading events… 1,200 of 3,400". Opened by a table row, a drawer attempt link or `?run=7&attempt=2`; cached per attempt until the project changes. A run starting during a replay only adds **Show current run**; a replay of the running attempt goes to the live view. An ended run's live view has **Past runs**.
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER`, a fresh fastapi-react project in a scratch home, through the routes the table and replay read; the window itself wasn't opened): `blocked` gave run 1, T01, Blocked "gates failed after 3 retries: just test", 4 attempts, 36 s, 9k tokens; after a discard, `happy` gave run 2, T01, Needs approval (the fake plan marks T01 review-required), 1 attempt numbered 5, 3,750 tokens, no end time. Run 1's attempts 1, 2 and 4 replay with 28, 23 and 26 events; attempt 4 has install and lint passed, test failed, no review (404 `not_ready`) and the diff of attempt 1's one added file.
- Tests: daemon (the columns for a merged, a blocked and a cancelled run, `kind`, a run finishing between two pages not repeated, `total` per window), Vitest (each outcome as icon + label, Load more, row → replay, chip → drawer, loading/empty/error; banner text and arrows, the three panels per attempt, no controls, no `subscribeEvents`, paging with the count, the per-attempt cache; a run starting during a replay, the running attempt → live; the drawer link and a reload on `?run=&attempt=`).
- Docs: `api.md` (list fields, `kind`, `total`); DECISIONS 377–379.
