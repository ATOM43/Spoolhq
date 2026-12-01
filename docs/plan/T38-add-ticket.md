### T38 · Add ticket

Add a ticket by hand from the Tickets tab. *Depends on: T37 · 1.5 h*

- **Add ticket** opens an empty drawer in edit mode; the daemon assigns the next free number.
- The same validation as a plan.
- Saved as Draft before approval, or Ready when appended to an approved plan.

Done when:

- [ ] A ticket added in the app appears as a file with the next free number
- [ ] A new ticket with an unknown dependency or a cycle can't be saved, and the error names the field

## Progress

## T38 · Add ticket

- Plan: T41 · Draft tickets with the planner (depends on T38, T15, 2.5 h) and T42 · Existing repo onboarding (depends on T36, 2.5 h) added to Phase 4; T23 also depends on both; 41 tickets, 96 h; the critical path is unchanged: T01 → T02 → T04 → T05 → T06 → T13 → T19 → T20 → T32 → T33 → T34 → T35 → T36 → T21 → T37 → T22 → T39 → T40 → T23 → T26 (44 h).
- Daemon: `POST /api/projects/{name}/tickets` (`title`, `scope`, `done_when`, `depends_on`, `estimate_h`, `review_required`, `phase`; 201 with the ticket and its ETag) through `services/scheduler/create.py`: the number after the highest in `tickets/` (invalid files count, gaps never filled), `<id>-<slug>.md`, `ready` or `draft` while a draft plan waits, 422 with `depends_on` / `done_when` and nothing written, all under the project's edit lock (`edit_lock`). `spool tickets new` with `--scope-file` or stdin. The implementer's prompt (and `spool prompt show`) leaves `<spec>` out when `CONTEXT.md` is blank or the starter. TS client regenerated.
- Desktop: **Add ticket** in the Tickets toolbar and in the no-spec ("Write a spec and generate a plan, or add a ticket yourself.") and no-plan states, disabled with its reason during a run or planning; `?ticket=new` opens `NewTicketDrawer` ("New ticket", "Assigned on save") on `TicketEditForm` with no ticket, which takes an optional pre-filled `draft` for T41; Save creates, opens the saved ticket's drawer and refreshes the list; Cancel, ✕ and Esc ask once there is text; a 422 shows at its field. Replay: a **Run** column ("Run 2 · attempt 5") in the past-runs table, the banner "Run 2 · attempt 5 (1 of 1 in this run)", and "This attempt doesn't exist in run 2." with **Back to past runs** before any event is fetched.
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=happy`, a scratch home, through the routes the app calls; the window itself wasn't opened): a project created from an existing repo (one commit, a pytest test command) with the starter `CONTEXT.md`: `has_spec` false, no tickets, `next_ticket` null. `POST …/tickets` answered 201 with T01 `ready` and wrote `T01-add-a-smoke-test-quoted.md` (the title had `;` and quotes); a second one depending on T09 answered 422 `depends_on` and wrote nothing. `next_ticket` became T01, `run/next` started run 1, and 6.7 s later it was `done` in 1 attempt (3,750 tokens): the real test gate passed, the reviewer approved, merged as `8d47670` with tag `ticket/T01`; `spool prompt show` has no spec section.
- Tests: daemon (T43 after T01–T42 with its file and ETag, T06 after T01/T02/T05, an invalid file's number skipped, ready with no plan and an approved plan, draft with a waiting plan and approved with it, 422 with the field and no file for an unknown dependency, a cycle, an empty "Done when", a blank title and a client id, 8 parallel creates with 8 ids, a title with quotes and `;`, byte-identical round trip, the CLI writing the same file as the API with stdin and `--scope-file`, a hand-added ticket run end to end by the fake runner with no spec section in its prompt, the prompt with a real spec minus its section equal to the starter-spec prompt, `next_ticket` with and without a ticket), Vitest (the empty form, Save → the new id and row, Cancel closing or asking, a 422 at its field, the disabled reason during a run, pre-filled values, the two empty states, guidance and Home status with a ticket and no spec, Run next enabled, the table and banner labels, a missing attempt fetching no events).
- Docs: `api.md` (adding a ticket), `context.md`, `ticket-format.md`, `README.md`; DECISIONS 380–384.
