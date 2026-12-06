### T85 · A flag set on an action clears on every outcome

Find why approving a plan left planning on and a finished ticket still showed as running, fix that cause, and make busy state derived from the daemon. *Depends on: T32, T39, T40 · 3 h*

- Trace both reported paths hop by hop (daemon event, Rust forward, subscriber, query invalidation) and say whether they share a cause.
- Fix the cause, then the two symptoms: after Approve plan, Run next and Run all work with no reload; after a ticket ends, the Run tab shows its terminal status.
- Enabled state and status badges come from server state through TanStack Query; a local flag stays only for a mutation in flight and clears on success, failure and cancellation.
- Audit every frontend flag set by an action, with a verdict per entry; fix each one that is this defect and report the rest.
- On mount and after a reconnect, the affected screens read the current state from the daemon, so a terminal state reached while the app was closed shows when it opens.
- No dead end on a touched screen; every disabled control says why.
- Out of scope: responsive layout (T86), the reviewer all-roles validation (T79), the run-loop states and the gate outcome words, and the backend beyond publishing a missing terminal event.

Done when:

- [ ] The cause of both bugs is traced and reported hop by hop, and whether they share one is stated plainly
- [ ] After approving a plan, "Run all tickets" and "Run next ticket" work with no reload
- [ ] After a ticket finishes, the Run tab shows its terminal status
- [ ] Both clear correctly when the action fails, not only when it succeeds
- [ ] Enabled state and status badges are derived from server state; a local flag remains only for an in-flight mutation and clears on every outcome
- [ ] Every flag of this shape is listed with a verdict, and every instance of this defect is fixed
- [ ] A screen mounted after a run finished, or reconnected after a dropped event, shows the correct state
- [ ] No screen you touched has a dead end, and every disabled control says why
- [ ] Plan.md, the T85 file and the totals are updated
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**Cause, hop by hop.** The daemon publishes `run.status` from `RunLog.set_run_status` on every change, terminal ones included, after commit. Rust's `events_subscribe` forwards every envelope with a `seq` and replays from the last one after a reconnect. `useProjectEvents` invalidates `["runs", project]` and the project's tickets on every `run.*` event. So no event was lost and no query went stale. The fault was in how the app read `GET …/runs/current`, and both bugs share it: the app treated a marker as "busy" when the marker isn't ended by any event.

- **Planning stayed on.** `panelState` and the Spec tab's `planState` took any running `plan` run for the planner. But approving starts a second `plan` run, the acceptance-case writer (`PlanService._start_cases`). It blocks no ticket run, yet it ran for minutes, one agent turn per ticket, with Run next and Run all disabled as "Planner is running". The Tickets tab had the same shape the other way round: it trusted `plan.state == "planning"`, which lasts until the planner's thread exits, just after its last event.
- **Running after the end.** `panelState`, `RunTab`, the drawer's `PrimaryAction` and the Add ticket button trusted `active`. The run loop clears `active` in `_release`, after the run's last event and with no event of its own (in Run all, after picking the next ticket and the unattended summary). A refetch landing in that gap cached `active: true` beside a `done` run, and nothing ever refetched it. The header kept "Running T01" with Pause and Cancel.

**Fix (frontend only; no daemon change).** `entities/run` gains `isRunLive` (`active` and status `running` or `paused`) and `isPlannerRunning` (a running `plan` run and the plan's state `planning`; while one answer is still loading, the other decides). The run's status changes inside the terminal event, so the event's own refetch settles both. They replace the five raw reads. Decisions 619–621.

**Audit**, by action flag and outcome (success, failure, cancel, reload):

- Fixed, this defect: `active` in `panelState`, `RunTab` (`live`), `ProjectPage` (live dot), `PrimaryAction` ("A run is already going"), the Add ticket reason; "running plan run = planner" in `panelState` and `planState`; `plan.state` alone in `TicketList`.
- Correct: `useRunAction`, `useApprovePlan`, `useGeneratePlan` and the drawer's start and approve buttons use `isPending`, which TanStack clears on success and failure and a reload drops. `NewTicketForm` and `NewProjectForm` keep a job id and read the job's state from its query. `ProjectSettings` and the autosave `saving` clear in `finally`. Confirm-dialog flags (`confirmCancel`, `confirming`, `stopping`, `leaving`) clear on both buttons and are lost on reload with nothing sent. `RunTab`'s `watched` is a run id; its status comes from `useRun`.
- Separate, not fixed: `planState.failure` reads a blocked acceptance-case run as "Planning failed" and offers Retry, which re-plans. That is a misattribution, not a stale flag. Also, a stream that stops for good (4401 or 4404) is never resubscribed.

**Reconnect.** Rust replays everything after the last `seq` on reconnect, and the bridge resumes from the last `seq` it saw when it is mounted again. Every query refetches on mount. Since busy state now follows the run's status, a terminal event replayed late, or none at all (the app opened after the end), still settles it.

**Tests.** `StaleState.test.tsx` drives the real panel with the daemon's own `run.status` and `run.started` envelopes. It covers Approve plan succeeding and failing, a run ending done and blocked, the app opened after the end, a terminal event missed while closed, and Cancel run's in-flight flag on failure and on dismiss. Five of its eight fail without the fix. `live.test.ts` covers both helpers for every terminal status. A new TicketList test covers a stale `planning`, and two fixtures now answer `active` with a run, as the daemon does. Only component tests prove this: the app was not run against a live agent.
