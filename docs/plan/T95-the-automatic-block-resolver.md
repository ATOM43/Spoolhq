### T95 · The automatic block resolver

In an unattended run, a separate agent may resolve a blocked ticket by changing only its "Done when" items, its acceptance cases or the note to the implementer, with limits enforced in code, every change recorded, revertible and flagged. *Depends on: T92, T90, T93 · 5 h*

- **When.** Only with `run.unattended` and the new `run.resolve_blocks` (default off) on, at most `limits.max_resolutions` (default 2) times per ticket, and never twice for one failure fingerprint (T71). Otherwise, and always in attended mode, a block waits for a person.
- **What it sees.** The ticket's scope, interface, items and assertions, the block reason, the reviewer's results and reasons, the failing gates' output and the change. Never the implementer's run note or reasoning.
- **What it produces.** One structured answer: a note, an item edit, a case edit, or a decline with a reason. It states no verdict; one it states is ignored and recorded.
- **What it may never touch**, checked in code on the change produced, by path and by section: source files, `project.yaml` and settings, gates, thresholds, commands, budgets, the scope and interface sections, verdicts and item results, lockfiles and manifests.
- **An item may not shrink:** at least as many assertions as before.
- **A resolved item is never gate-checked again:** it goes to the reviewer for the rest of the ticket.
- **Visible and reversible.** Each resolution is its own commit by SpoolHQ's resolver. The run records every text before and after, and the ticket stays marked in the Run tab, the drawer and `spool runs show`. It takes the merge policy's stricter path: a pull request with a remote.
- **If it doesn't work, stop.** A ticket still rejected blocks with the block and what the resolver tried.
- Out of scope: T94, the no-progress stop, the attempt cap, the failure classes, T100's coverage arithmetic and the reviewer's rules. [automatic-block-resolution.md](../design/automatic-block-resolution.md) argues against automatic edits; its reasons are the limits above.

Interface:

- `run.resolve_blocks`, `limits.max_resolutions` in `project.yaml`.
- Event `resolution`; `resolutions` on `GET …/runs/{run_id}` and `GET …/tickets/{ticket_id}`; merge-policy rule `resolver_touched`.

Done when:

- [x] The resolver acts only with both settings on, at most twice per ticket and never twice on one fingerprint <!-- check: gate:test -->
- [x] It sees the artifacts and the change, never the implementer's reasoning <!-- check: gate:test -->
- [x] It answers with a structured note, item edit, case edit or decline, and a stated verdict is ignored and recorded <!-- check: gate:test -->
- [x] Every path and section outside the allowlist is refused in code, with a test each <!-- check: gate:test -->
- [x] An edited item keeps its assertion count and is never gate-checked again <!-- check: gate:test -->
- [x] Each edit is its own revertible commit with its texts before and after, and the ticket is marked for good <!-- check: gate:test -->
- [x] A touched ticket takes the merge policy's stricter path, and one still failing blocks with the block and the attempt <!-- check: gate:test -->
- [x] The setting is off by default and says what it allows <!-- check: gate:test -->
- [x] T18's real block is resolved by narrowing item 3, asserted by name <!-- check: gate:test -->
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

## Progress

**2026-12-23.** `drive_ticket` wraps `drive`: after a block, `resolver.resolve` asks the planner's backend in an empty repository, `resolver_answer` parses the answer, applies the limits and checks the produced change against the allowlist, and one `resolution` event records the outcome (708–716). No schema version, no new dependencies.

- **Where edits live.** Ticket files are not in git, so an edited item's text goes to the ticket's case file on its branch, under `resolved`, and is laid over the ticket wherever it is judged. The ticket file keeps its own words.
- **Own commits.** `land_resolutions` replays each resolution below the agent's squash, locally and in a pull request. A note changes no file, so it has no commit.
- **Marked.** `resolver_touched` is never waived: a pull request with a remote, local approval without one.
- **Shown.** The Run tab and the drawer share one component from `entities/run`; `spool runs show` prints the same list.

No real resolver was run: every test uses a `FakeRunner` answer, so how well a real model tells a wrong ticket from wrong work is not measured.

A resolution can still let failing work pass: an item reworded to claim less with as many assertions, a case withdrawn or weakened so that only the reviewer is left to object, an item with no recorded assertions (floor of one), or a note that settles a gap the wrong way. In each the reviewer still judges the item, and a person sees the ticket before main.

**2026-12-23, follow-up.** A resolved item is replaced whole, however many lines it spans, and its recorded text before (`was`) is the whole item too, so an edit you make to any of its lines still wins (717). Tested with T18's real item 3 and its line breaks.

Known gap: a "Squash and merge" on GitHub folds the resolver's commit into the agent's, and nothing in SpoolHQ prevents it.
