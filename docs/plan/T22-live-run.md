### T22 · Live run

Watch the current run as it happens. *Depends on: T37 · 2 h*

- Daemon: the agent's messages, tool calls and results, file edits, usage, denials and stream warnings stored as run events; `step` events (`worktree`, `implement`, `gates`, `review`, `policy`, `integrate`, each `running`, `passed`, `failed` or `skipped`, with the attempt number; a retry starts again at `implement`); `GET /api/projects/{project}/runs/{run_id}/events?attempt=N&after=<seq>&limit=` (default 500, max 2,000, oldest first, `next_after`).
- Opening the Run tab mid-run loads the current attempt's events from its start, then subscribes from the last `seq` loaded; events are kept per attempt, deduplicated and in `seq` order; a new attempt switches the view.
- Header: ticket chip and title (opens the drawer), "Attempt 2 of 4", backend, elapsed time, usage; the step indicator Worktree → Implement → Gates → Review → Policy → Integrate with icon + label.
- Transcript (60%): agent messages as safe Markdown; tool calls as collapsed rows (tool, file or command, duration) that expand to at most 200 lines of plain text; denied commands as a red row; file edits with line counts; stream warnings and usage-limit pauses as muted rows; nothing clickable or rendered as HTML; auto-scroll with "Jump to latest"; the last 500 rows with **Show earlier**.
- Right panel (40%): the Gates, Review and Diff labels with "Details come in T39".
- Result panel at the end of a run: merged (with the next ticket), blocked (**Unblock**), needs approval (**Review**), paused by a usage limit, cancelled or interrupted (**Run next**).
- No active run: no runs yet, the last run's summary with **Run next**, a finished `?attempt=N` with **Show current run**, loading and error states.

Done when:

- [ ] A full fake run plays live with no reload
- [ ] Opening the Run tab mid-run shows the attempt from its start, with no gaps or duplicates
- [ ] The result panel names the outcome and its next action

## Progress

## T22 · Live run

- Plan: T22 split into T22 · Live run (this, 2 h, depends on T37), T39 · Run details (2 h, depends on T22) and T40 · Past runs and replay (2 h, depends on T39); T23 and T25 depend on T40; 39 tickets, 91 h; critical path T01 → T02 → T04 → T05 → T06 → T13 → T19 → T20 → T32 → T33 → T34 → T35 → T36 → T21 → T37 → T22 → T39 → T40 → T23 → T26 (44 h).
- Agents: `ToolResult` (id, text, is_error) from the Claude stream parser; `FileEdit.added`/`removed` from the Edit, MultiEdit and Write input (Codex: neither).
- Daemon: the implementer's events stored on its attempt (`services/runloop/transcript.py`): `agent.message`, `agent.tool_call`, `agent.tool_result` (first 200 lines and the count), `agent.file_edit`, `agent.usage`, `agent.denied`, `agent.rate_limit`, `agent.warning`. `step` events (`worktree`, `implement`, `gates`, `review`, `policy`, `integrate`; `running`/`passed`/`failed`; the attempt number). `GET …/runs/{run_id}/events?attempt=&after=&limit=` (500 default, 2,000 max, `next_after`; an attempt's window by `seq`, with its run-level events). TS client regenerated.
- Desktop: `entities/run` (`useRun`, `useRunEvents`, `mergeEvents`), `widgets/run-view` (header with ticket chip and title, "Attempt n of N", backend, elapsed, usage; step indicator; transcript with Markdown messages, collapsed tool rows with duration and at most 200 lines, red denied rows, file edits with `+n −m`, muted notes, Jump to latest, last 500 rows with Show earlier; Gates/Review/Diff labels for T39; result panel for merged with View next, blocked with Unblock, needs approval with Review, usage-limit pause, cancelled and interrupted with Run next; Last run, No runs yet, a finished `?attempt=N` with Show current run), `pages/project` `RunTab`.
- Not run live: the daemon has no setting to use the fake runner in `just dev`, so no fake ticket ran through the app; the tests play fake runs instead.
- Tests: daemon (steps of a happy run in order, a gate failure then attempt 2 at implement, the transcript on its attempt with counts and results, payload cuts, a recorder that can't write, the events route paging 1,200 events as 500/500/200, a limit over 2,000, attempt windows, 404), Vitest (a full run live to "Merged as …" with one load, mid-run open with no gap or duplicate, failed gates red then attempt 2, denied row and "Showing 200 of 450 lines", inert script/image/`javascript:`, Jump to latest, View T16, each result kind and its action, the no-run states, a finished and a running `?attempt=N`, loading and Retry).
- Docs: `api.md` (the events route, every event type), `architecture.md`; DECISIONS 367–371.
