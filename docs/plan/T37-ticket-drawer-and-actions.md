### T37 · Ticket drawer and actions

Act on one ticket: edit it, run it, unblock it or approve it. *Depends on: T21 · 2.5 h*

- The drawer's primary action by status (spec section 7 table); "Why it needs you", Attempts and Git sections.
- Editing when Draft, Ready or Blocked, with the ETag and a "Changed on disk · Reload · Keep mine" bar.
- One note-to-agent dialog, shared by Unblock and Request changes.
- **Approve and merge** through a confirm in local mode; the PR link in GitHub mode.

Done when:

- [ ] Edits round-trip to the ticket files and survive a reload
- [ ] Each status shows its one primary action, and every disabled action says why

## Progress

## T37 · Ticket drawer and actions

- Plan: T38 · Add ticket added (Phase 4, depends on T37, 1.5 h); 37 tickets, 88 h; the critical path is unchanged (nothing depends on T38): T01 → T02 → T04 → T05 → T06 → T13 → T19 → T20 → T32 → T33 → T34 → T35 → T36 → T21 → T37 → T23 → T26 (38 h).
- Routes: no new route. `POST …/unblock` gained `reset_retries` (default true; `retries_reset_after` in its log event, counted by `retries_used`); `note` on unblock and reject is required (422 `note`). `GET …/tickets/{id}` answers `TicketDetail`: `run` (latest, with policy rules and PR), `attempts` (all runs, with `run_id`), `git` (`branch`, `commits`, `diff_lines`, `commit`, `commit_url`, `tag`, `pr_number`, `pr_url`, `pr_state`, `pr_checked_at` from the poller's memory). `PUT` refuses a `running` or `awaiting_approval` ticket (409 `ticket_locked`) and a changed `depends_on` with an unknown id or a cycle or a changed body without "Done when" (422 with `meta.depends_on` / `done_when`), writing nothing. TS client regenerated.
- Desktop: drawer header with one primary action by status (Run this ticket → Run tab; disabled "Waits for T02, T03" with chips, "Approve the plan first", "A run is already going", "Set up an agent first…" with Open Settings; Open run; Unblock; Approve and merge through a confirm with diff size and fired rules, then "Merging…" / "Merged as a1b2c3d" / the error, plus Request changes; Copy PR link (#n) with its state; Copy commit / Copy commit link). `features/agent-note` (D3, 480 px, note 1–4,000, reset toggle on for Unblock, Run tab on success). New sections: Why it needs you (blocked reason with its attempt, rule chips, PR state and last check), Attempts (rows → Run tab with `?attempt=`), Git; each with loading and error states. `features/ticket-edit`: Edit when Draft/Ready/Blocked (locked note otherwise), title, Scope and "Done when" as markdown, dependency checkboxes, estimate 0.5–8 h in 0.5 steps, review required; Save with If-Match, the 412 bar (Reload · Keep mine), 422 at its field, Cancel and ✕ ask before dropping changes. `shared/ui` `Textarea` and `useCopy`.
- Tests: daemon (unblock with and without the reset, reject/unblock without a note 422 and the body flag passed, cycle/unknown dependency/empty "Done when" 422 with the field and files unchanged, edit while running 409, title-only edit changes one line, locked round-trip fixtures, the detail's run/attempts/git after a merge, branch and diff while blocked, PR open/merged with the check time and commit URL), Vitest (each status's one action, Waits-for chips, every disabled reason, Unblock and Request changes bodies and the Run tab, Approve confirm → merged / merging / error, rule chips, attempts, git, each Copy, locked notes, save and reload, estimate steps, 422 at its field, 412 bar with Keep mine and Reload, Cancel and ✕ confirms, body split/join keeping bytes).
- Docs: `api.md` (editing a ticket, ticket detail, unblock body), `run-loop.md`; DECISIONS 359–366.
