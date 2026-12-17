### T72 · The reviewer checks scope too, and code decides the verdict

In dogfood run 2 the reviewer gave three different verdicts on the same work, approved a frontend-only ticket that changed the backend's API, and marked an item met on the strength of the agent's own run note. The model now reports what it observes, and code decides what that means. *Depends on: T12 · 3 h*

- **Code computes the verdict; the model never states one.** The reviewer returns a result and evidence per "Done when" item, and scope findings. Every item `met` and no finding is `approved`; any `not_met`, any `not_checked` or any finding is `changes_requested`. A verdict in the answer is ignored and recorded.
- **Three results per item**: `met`, `not_met`, `not_checked`. `not_checked` means the diff and the repository can't show it, and is never a pass. A `met` or `not_met` names at least one changed file with a line range or a symbol; without that, code downgrades it to `not_checked` with the reason recorded. The model isn't asked again.
- **Scope findings**: the reviewer gets the ticket's scope and the changed files, and reports each change outside the scope as a file and one line. A finding for a file that wasn't changed is dropped and recorded. The plan file, the decision entries, `PROGRESS.md` and the ticket's own file are never findings; that list is in one place in code.
- **Not a dead end**: a ticket blocked on a `not_checked` item says the plan is at fault, names the item and is cleared by the existing unblock with a note. `spool` prints the same.
- **The Review tab** shows each result as icon + label, its evidence, a downgrade, the scope findings, and the computed verdict with its rule.
- Out of scope: the reviewer's model, backend and temperature; any numeric score; a second review pass or a retry of the reviewer; the gate vocabulary, the failure classes, the attempt cap and the no-progress rule; the coverage ratchet (T73).

Done when:

- [x] The reviewer produces per-item results and scope findings only; the verdict is computed in code from the rule above
- [x] A model-stated verdict is ignored and its occurrence recorded
- [x] Items are `met`, `not_met` or `not_checked`, and `not_checked` is never a pass
- [x] A `met` or `not_met` without file evidence in the change is downgraded to `not_checked`, with the reason recorded
- [x] Scope findings are reported per file, validated against the change, and any finding yields `changes_requested`
- [x] The run-2 regression case, a frontend ticket changing a backend API with all items met, now returns `changes_requested`
- [x] A `not_checked` block names the item, says the plan is at fault, and clears through the existing unblock-with-a-note path
- [x] The Review tab shows results, evidence, downgrades, findings and the computed verdict with its rule
- [x] Plan.md, the T72 file and the totals are updated
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-17.** The reviewer reports, `services/review/verdict.py` decides (decisions 634–639).

- **Answer**: a `<review>` block with `items` (`index`, `result`, `evidence`, `reason`) and `scope_findings`. `verdict` is the one extra key accepted, only to record it as ignored; any other (`score`, `summary`) is invalid, as before. `scope_findings` is required, so skipping the scope check is not read as "none".
- **Code**: `check_review` drops what the change doesn't support, `compute_verdict` gives the verdict and its rule, `always_in_scope` holds the allowance, `plan_problem` writes the message about unverifiable items. `review.json` gains `rule`, `scope_findings`, `ignored` and, per item, `result`, `evidence` and `downgraded`. Older files are still read.
- **Run loop**: `machine.after_rejection` blocks at once when unverifiable items are all that is wrong, else retries as before and names them if the ticket ends blocked. Scope findings are `scope <file>` in the failure and "out of scope, undo it" in the retry prompt. The review's diff starts at the merge base with main, so main's files are never blamed on the ticket.
- **Surfaces**: the Review tab, the drawer's "Done when" list, `spool review`, the pull request body.
- **Real reviewer**: five reviews with Sonnet (the seeded diff, recorded as the new fixture, and four throwaway repositories: the run-2 scope case twice, a clean ticket, an unverifiable item). All five came out as intended, none stated a verdict, and no evidence was downgraded. Those diffs are small.
