### T105 · Approval commits the UI spec and protects it

Approving a plan puts its UI spec into the repository, and no ticket can change it. *Depends on: T103, T104 · 3 h*

- `docs/ui/spec.md` and `docs/ui/screens/<id>.md`, made from `UI.md` and joined back by two pure functions; a finished screen keeps its description.
- A missing or broken `UI.md` blocks approval, with a problem in the draft banner.
- Approval commits the new reference images, then the spec, then applies the stack and readies the tickets; approving again never commits the same spec twice.
- A ticket that changes the committed spec goes back to the agent.
- The approve dialog, the API and the CLI say what is committed; a file changed on the default branch gives a warning.
- The limit per screen is 5,000 characters.

Done when:

- [x] Approving a plan with a UI commits its spec, in `docs/ui/spec.md` and one file per screen
- [x] A failed commit leaves every ticket a draft, and approving again never commits the same spec twice
- [x] A missing or broken `UI.md` stops the approval and says why
- [x] A later plan never loses the description of a finished screen
- [x] A ticket that changes the approved spec is sent back
- [x] The user is told before their screenshots are committed
- [x] Projects without a UI behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Daemon: `services/uispec/files.py` (`split_spec`, `join_spec`, pure); `services/planner/ui_commit.py` (`check_ui`, the former `screen_findings`, and `commit_ui`); `approve_plan` moved from `store.py` to `services/planner/approval.py`, because the UI spec modules import `store.py`; `commit_files` in `services/git/direct.py`, which `commit_file` now uses; `edited_ui_spec` in `runloop/guards.py`.
- `GET …/plan` has `ui_commit`; the approve dialog and `spool plan approve` say what is committed.
- Tried with the fake runner's `ui-spec` scenario on a scratch project: without `UI.md` the approval was refused, then it made the image commit and the spec commit; after an edit to a screen file on main the next draft had the warning, and approving replaced the file.
- Settled where the ticket was silent: a staged image counts as an uncommitted change; a `.png` that isn't a PNG or JPEG inside is never added; the edit warning shows only when approving really replaces or deletes the file; a kept description that no longer fits blocks approval; committed files have LF line endings.
- `commit_file` checked for links only after it had made the folders, so a linked parent could get new folders outside the repository. The check now comes first.
- Known limit: the design run's prompt still asks for one to three lines about each `existing` screen. If the agent writes them as text, they replace the finished screen's longer description, as the rule says that a new text wins.
- Decisions 802 to 806.
