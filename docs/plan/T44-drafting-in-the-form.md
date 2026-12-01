### T44 · Drafting in the form

Draft tickets from a few lines in the Add ticket form. *Depends on: T41 · 2 h*

- A Describe it box and **Draft with planner** in the empty form, disabled with the daemon's reason.
- "Drafting…" with Cancel, polling the job.
- One draft fills the form; two or three drafts show as tabs D1 to D3, each the normal edit form.
- Problems next to their field and on their tab, with Save disabled until fixed.
- **Save all** through the batch route.
- Discard, a confirm when closing with drafts, and Try again on a failed job.

Done when:

- [ ] A few lines produce a draft that opens in the form, unsaved
- [ ] Two or three drafts show as tabs and save together with Save all
- [ ] A draft with problems can't be saved until fixed

## Progress

## T44 · Drafting in the form

- Desktop (`features/ticket-edit`): `NewTicketForm` puts **Describe it** (1–2,000 characters with a counter) and **Draft with planner** above the empty Add ticket form; the button is disabled with `SET_UP_FIRST` (and **Open Settings**), the project's `no_commands` message, or while its own job runs; a start refusal shows its message. While drafting: "Drafting…" with a spinner and **Cancel** (the cancel route); the job is polled every 500 ms only while `running` (`model/drafting.ts` `useDraftJob`). One draft fills the form with "Drafted by the planner; check it before saving." and saves through the single create; two or three show as tabs D1–D3 (`DraftTabs`), refs in the dependency picker, a ✕ with a confirm that also drops the ref from the other drafts (with a note on their tab), and **Save all** through the batch route, then the first new ticket's drawer, "Added T46, T47" and a refreshed list. Problems sit next to their field, tabs get an icon + count marker, an edit clears its field's problem, and Save / Save all say "Fix 2 problems first" until all are clear; a batch 422 lands on its tab and field. **Discard** keeps the Describe it text, a failed job shows its message with **Try again**, closing with drafts or while drafting asks first.
- `TicketEditForm` gained a controlled mode (`value`, `onChange`, `drafted`, `batch`, `refs`) and lists unknown dependencies so they can be unticked; `NewTicketDrawer` passes the blockers and owns the close confirms. No daemon change.
- Tests (Vitest, `shared/api` mocked): each disabled reason, spinner and cancel, polling stopping when the job ends and when the drawer closes, one draft through the single create, three tabs with ref dependencies and removal, problems and their markers and count, Save all with the toast, a batch 422 on the right tab, Discard, Try again, close confirms, an inert `<script>` / `<img onerror>` / `javascript:` scope; `draftsOf` and `batchError` units.
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=ticket-draft`, a fresh empty-repo project with `true` as its commands; the requests the form sends, since the Tauri window wasn't driven by hand): agents reported the fake runner and the project no idle reason (button enabled); "split: add CSV export" was polled 7 times until `succeeded` with D1 (3 h) and D2 (2.5 h, depends on D1), no problems; Save all's batch answered 201 with T01 and T02, and the list showed both `ready`, T02 depending on T01.
- Docs: DECISIONS 407–408.
