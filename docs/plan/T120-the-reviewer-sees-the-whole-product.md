### T120 · The reviewer sees the whole product

The reviewer gets the product around the ticket and reports where the change clashes with it. A proven problem goes back with its fix, or to the open ticket that covers it. *Depends on: T114, T118 · 4 h*

- The plan, the neighbouring tickets, the progress notes, the decisions and the code map in the reviewer's prompt, each capped, escaped and left out when missing; never this ticket's transcript, summary or run note.
- A third kind of result, `product_problems`: `breaks`, `duplicates` or `contradicts`, with both places, the problem and the fix.
- Code confirms both files, then sends the problem back or hands it to the open ticket in `covered_by`.
- Two new sections in the implementer's prompt, the same details for the block resolver.
- Shown in the Review tab, the drawer, "What happened" and `spool review`.
- Out of scope: the UI spec for the reviewer, changes to scope findings or the merge policy.

Done when:

- [x] The reviewer's prompt has the plan, the neighbouring tickets, the progress notes, the decisions and the code map, each within its cap
- [x] It still never gets this ticket's transcript, summary or run note
- [x] A product problem counts only if code confirms both places it names
- [x] A confirmed problem sends the ticket back, and the implementer's next prompt says what is wrong, where, what it clashes with and how to fix it
- [x] A problem that an open ticket covers doesn't stop the merge and reaches that ticket's implementer
- [x] No case waits for a person where an ordinary rejection wouldn't
- [x] The app and `spool review` show the problems and what happened to them
- [x] The real check is reported, with what each run said
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-24** (decisions 748–750).

- **Context**: `services/context/product.py` cuts and escapes the blocks, `runloop/product.py` collects them for the run loop and `spool review`, `runloop/reviewing.py` builds the reviewer's inputs (moved out of `machine.py`). `read_repo_docs` takes the ticket's changed files to skip, area files of a `DECISIONS.md` index included.
- **What "confirms both places" means**: both files are checked, the location only for being given, as for evidence.
- **The code map** is now updated once more per attempt, for the review; the next attempt reuses it.
- **Room**: problems left by earlier reviews are dropped oldest first when the implementer's prompt has no room, so they can never block a ticket.
- **Not in the prompt**: in a repository with its own notes files, the repo's own `DECISIONS.md`.
- **Real check**: two runs of `spool review` on `codex-cli` with `gpt-6.3-astra` (Claude Code wasn't logged in), on a small repository with a shared `formatMm` that another page uses; the third run wasn't needed.
  - A page with its own copy: both items met, one `duplicates` problem at `HomePage.tsx`, `formatMm`, against `shared/lib/format.ts`, `formatMm`. Problem: "HomePage defines an identical copy of the shared millimetre formatter already used by PartPage. The two implementations could diverge when formatting requirements change." Fix: "Remove the local formatMm function from HomePage.tsx and import formatMm from @/shared/lib/format, as PartPage does." Changes requested.
  - The same page importing the helper: both items met, no problem. Approved.
  - The prompt grew from 5,391 to 9,040 characters and from 5,357 to 8,866.
