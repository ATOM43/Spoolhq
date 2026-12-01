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

## Progress

## T21 · Tickets tab and plan review

- Plan: T21 split into T21 (this, 2.5 h) and T37 · Ticket drawer and actions (2.5 h, depends on T21); T23 depends on T37; 36 tickets, 86.5 h; critical path T01 → T02 → T04 → T05 → T06 → T13 → T19 → T20 → T32 → T33 → T34 → T35 → T36 → T21 → T37 → T23 → T26 (38 h).
- Daemon: `GET /api/projects/{name}/plan` (`services/planner/overview.py`): `state` (`none`, `planning` from the live plan job, `draft`, `approved`), `generated_at`, `ticket_count`, `total_h`, `problems` (`invalid_ticket`, `unknown_dependency`, `cycle` with its members in order, `duplicate_id`, `missing_done_when`). `POST …/plan/approve` raises `PlanInvalid` → 409 `plan_invalid` with `problems`, nothing written. `GET …/tickets` items carry `activity` (attempts, usage, latest run id and reason) from one grouped query. TS client regenerated.
- Desktop: `entities/plan` (plan queries; generate moved from the Spec tab), ticket status badge and chip, `widgets/ticket-list` (search, phase filter, Show done; draft banner with counts, problems as links, **Approve plan** through D4 with tickets, phases, estimate, review-required and first up, disabled with "Fix n problems first"; **Re-plan** through its confirm; groups Draft · Needs approval · Blocked · Running · Ready · Done, empty hidden, Done collapsed; rows with chip, title, **Next**, phase, dependency chips solid/outlined, estimate, review icon, attempts, usage, status, reason and problem line; no-spec, no-plan, planning, no-match, loading and error states), `widgets/ticket-drawer` (520 px, `?ticket=`, Esc/✕, Scope, Done when with the latest review per item, Dependencies, Details, "no longer exists"). No Cancel planning: no endpoint.
- `remark-gfm` 4.0.1 in the shared Markdown (tables, disabled task-list checkboxes; raw HTML and `javascript:` still inert).
- Line limit covers `desktop/src-tauri/src/**/*.rs`; Clippy `too_many_lines` on (default 100). Nothing was over.
- Tests: daemon (summary none/planning/draft/approved, each problem's code and ids, invalid file, approve 409 with files unchanged, clean approve, ticket activity, a fixture `.rs` over 500 lines), Vitest (groups and Next, dependency chips, search/phase/Clear filters, banner counts, Approve disabled and through the confirm, Re-plan confirm, each empty state, loading and Retry; drawer from a row and a problem link, reload, Esc, ✕, dependency chip, unknown id, review per item; GFM checklists and tables; Done-when splitting).
- Docs: `api.md` (plan summary, `activity`, `plan_invalid`), `planner.md`; DECISIONS 352–358.
