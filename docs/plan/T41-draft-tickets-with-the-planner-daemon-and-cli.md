### T41 · Draft tickets with the planner (daemon and CLI)

Turn a few lines into one or more well-formed draft tickets, in the daemon and the CLI; the form is T44. *Depends on: T38, T15 · 2 h*

- `POST /api/projects/{project}/tickets/draft` with `{request}` (1 to 2,000 characters) starts a job (202, `job_id`): the planner role's backend in single-ticket mode, read-only, with the planner's policy and limits, given the request, the spec if it's real (starter text counts as none), the existing tickets' ids, titles and statuses, and the code map if Graphify is available, inside the context budget.
- Its own prompt file next to the planner's, editable the same way: tickets of 1.5 to 4 hours, work over 4 hours split into two or three tickets, each with scope, a "Done when" list ending with the project's test command, dependencies, estimate, review flag and phase.
- JSON with 1 to 3 drafts (`ref` `D1` to `D3`, `title`, `scope`, `done_when`, `depends_on` with existing ids or refs, `estimate_h`, `review_required`, `phase`); invalid JSON is retried once, then the job fails with "The planner's answer couldn't be read".
- Each draft is validated like a plan (schema, unknown dependencies, cycles across drafts and existing tickets, empty "Done when", estimate over 4 h); problems come back per draft as `{code, message, field}` and don't fail the job. No files are written; the result is kept 1 hour like other jobs, and Cancel stops the agent.
- Usage is recorded as a run of kind `draft`. The job refuses to start, with a reason the form can show, when no agent is ready, a run is going or planning is running.
- `POST /api/projects/{project}/tickets/batch` saves edited drafts under the shared ticket lock: real ids in draft order, refs rewritten, the whole set validated, all files written or none; same status rules as T38.
- `spool tickets draft` (request as an argument or from stdin) prints the drafts and their problems as markdown; `--save` saves them only when there are no problems.
- A `ticket-draft` fake-runner scenario: one draft, or two linked drafts when the request contains "split".

Done when:

- [ ] Plan.md lists T41, T44 and T45, with consistent table, totals and critical path
- [ ] A few lines produce one valid draft ticket, with no files written
- [ ] Work over 4 h is split into two or three drafts with dependencies between them
- [ ] An invalid draft comes back with its problems, and the CLI won't save it
- [ ] Saving several drafts writes all of them or none
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

## T41 · Draft tickets with the planner (daemon and CLI)

- Plan: T41 split into T41 (this, daemon and CLI, 2 h), T44 · Drafting in the form (Phase 4, 2 h, depends on T41) and T45 · Agent notes layout for projects (Phase 3, 2 h, depends on T14, T16); T23 also depends on T44 and T45; 44 tickets, 101 h; critical path unchanged (44 h).
- Planner (`services/planner/draft.py`, `prompt.py`): `draft_tickets` runs the planner backend once with its read-only policy, turns and budget and the new prompt `context/prompts/ticket-draft.md.j2` (overridable in `<workspace>/prompts/`): the request, the spec only when `has_spec`, existing ids/titles/statuses/phases, the code map; spec ≤ half and code map ≤ a quarter of `context.max_chars`. An unreadable `<drafts>` answer is retried once, then "The planner's answer couldn't be read"; each draft's fields are checked one by one, with `{code, message, field}` problems (`schema`, `unknown_dependency`, `cycle`, `missing_done_when`, `estimate_too_high`).
- Scheduler (`services/scheduler/create.py`): `create_tickets` (refs `D1`–`D3` → next ids in order, all files or none, written files removed on a failed write) shares `_create` and `ticket_problems` with `create_ticket`; `find_cycles` public.
- Daemon: `DraftJobs` (`services/runloop/drafting.py`) runs a job per request, kept 1 h, cancel stops the agent; refuses with `agent_unavailable` (backend `detect()` reason) or `run_locked` (a run going, the plan being generated). Usage is a run of kind `draft` (`RunKind`/`AttemptKind.DRAFT`, `runs/draft/<NNN>/`); `start_plan_run(kind)`; resume skips non-ticket runs. Routes `POST …/tickets/draft` (202), `GET …/tickets/draft/{job_id}`, `POST …/draft/{job_id}/cancel`, `POST …/tickets/batch` (201) in `api/routers/drafts.py`; TS client regenerated.
- CLI: `spool tickets draft <project> [REQUEST|stdin] [--save]` calls the daemon, prints the drafts and problems as markdown; `--save` refuses (exit 1) when any draft has a problem.
- Dev fake runner: scenario `ticket-draft`; every scenario's planner drafts one draft from the request, or D1 and D2 (D2 → D1) when it says "split".
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=ticket-draft`, a fresh empty-repo project with `true` as its commands): `spool tickets draft csvdemo "split: add CSV export" --save` printed D1 (3 h) and D2 (2.5 h, depends on D1) and wrote `tickets/T01-split-add-csv-export-part-1.md` and `T02-split-add-csv-export-part-2.md`, both `ready`, phase 0, "Done when" ending with `` `true` passes ``, T02 with `depends_on: [T01]`; the run log holds one `draft` run (`done`, "2 draft tickets", 1,200 in / 300 out tokens) and `runs?kind=ticket` is empty.
- Tests: planner (unreadable shapes, fences, cleaning, each problem code incl. a cycle through existing T01↔T02 and 6 h, drafts cycling among themselves, schema problems, the prompt's request/titles/no starter spec, spec trimming, one draft with no files written, split, retry then fixed message, cancel, refusals), scheduler (T46/T47 after T45 with D2 → T46, four invalid batches writing nothing, a failed write rolled back, two batches at once), runloop (job, `draft` run and usage, unreadable, cancel, no ready agent, planning, unknown/expired jobs, close), API (routes, request length, refusals incl. a run going, cancel, batch), CLI (print, `--save`, refusal with problems, failed job), devtools (`ticket-draft` scenario).
- Docs: `api.md` (Drafting tickets, Saving drafts together), `ticket-format.md` (Drafts and refs, command), `planner.md` (Drafting tickets), `runs.md`, `context.md`, `testing.md`, `architecture.md`; DECISIONS 400–406.
