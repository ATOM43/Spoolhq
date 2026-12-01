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
