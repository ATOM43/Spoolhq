### T21 · Tickets tab and plan review

Review the plan and see every ticket in one list. *Depends on: T15, T36 · 2.5 h*

- `GET /api/projects/{project}/plan`: `state` (`none`, `planning`, `draft`, `approved`), `generated_at`, `ticket_count`, `total_h` and `problems` (`{code, message, ticket_ids}`: cycle, unknown dependency, duplicate id, missing "Done when"); `POST …/plan/approve` answers 409 `plan_invalid` with the problems and changes nothing.
- Tickets tab: search, phase filter, "Show done"; a draft banner with counts, problems as links to their ticket, **Approve plan** behind a confirm (disabled while problems exist) and **Re-plan**.
- One list grouped Draft · Needs approval · Blocked · Running · Ready · Done (empty groups hidden, Done collapsed), the next ticket marked; empty, planning, loading and error states.
- A read-only ticket drawer (`?ticket=`): scope, "Done when" with the latest review result, dependencies and details.
- `remark-gfm` in the safe Markdown component; Rust files under the 500-line limit and Clippy's `too_many_lines`.

Done when:

- [ ] A plan with a cycle cannot be approved, and the problem links to the ticket
- [ ] Tickets are grouped by status, with the next ticket marked, and every row opens its drawer
- [ ] Markdown checklists and tables render; raw HTML still doesn't
- [ ] Rust files are covered by the line limit, and Clippy's `too_many_lines` passes
