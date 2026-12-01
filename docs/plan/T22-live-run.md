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
