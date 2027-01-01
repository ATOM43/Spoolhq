### T145 · Report bug

A bug is the second kind of brief, on the code that features have, in the daemon, the CLI and the app. Everything that isn't said here works for a bug as for a feature. *Depends on: T142, T143 · 3 h*

- **The report** is `bugs/B01-<slug>.md` in the plan's folder, with the frontmatter of a brief ([design](../design/open-project-and-the-plan-in-the-repository.md)). Ids are `B` and at least two digits, with their own numbers. Its sections are `## What happened`, `## What should have happened` and `## How to get there`, written and read by code. The first two are needed and a missing one is asked for; together at most 20,000 characters. A heading typed inside a field becomes a deeper one.
- **One function reads a brief of either kind**: reading the repository, moving the plan both ways, one id twice, damaged files and briefs that are gone work for both. A ticket's `feature` holds the id of its brief, so `B01` too.
- **Planning a bug** takes `B01` where it takes `F01`. No `CONTEXT.md` is needed; a confirmed one is given as `<product>`. There is no design run ("a bug keeps the design"). The planner gets the list of the approved screens, and a ticket may name `existing` ones, which stay and never count as work. Approving commits nothing for the UI. The planner's run gets the reference images named `B01-…`, and nobody else does.
- **The prompt** is the same template with a bug's own rules: find the cause first and name it in the `scope`; one ticket, unless the report holds two bugs with different causes; the first "Done when" item states what should happen; another asks for a test that fails today; fix the cause wherever the same mistake stands, and nothing else; an unknown cause is an `assumed` entry, and the ticket starts with finding it.
- **Code checks** that the first item of a ticket covers the parts under "What should have happened". It is asked about once and is a warning after that. Parts of the other two sections may be `context` without a reason.
- **CLI and API**: `spool bug add|list|show|edit|plan|discard` on the code of `spool feature`, each refusing an id of the other kind. The routes stay `/features`; `POST` and `PUT` take `kind`, and for a bug `happened`, `expected` and `steps`. Views have them too.
- **In the app** the New work dialog has a choice, Feature or Bug, and no second button. Changing it keeps the title, the screenshots and what was typed for the other kind. Lists, groups, the banner, the brief's view and discarding work for both. "Fixed" is a bug that is done.
- `CONTEXT.md` isn't changed. The gate that proves the bug is T146.

Done when:

- [x] A report becomes a draft ticket that states the expected behaviour in its first item
- [x] A missing expectation is asked for
- [x] The ticket names the cause, shown by a real run
- [x] The ticket links to the report, and the report can be read from it
- [x] Features work as before, prompts included
- [x] `CONTEXT.md` isn't changed
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

A bug can be reported, planned, approved and discarded with the code, the routes and the screens of features.

- **Daemon.** `services/tickets/reports.py` writes and reads the three sections; `briefs.py` reads a brief of either kind, by its path in the plan's folder. `planner.md.j2` has a branch for a bug. The coverage check wants the expectation in a ticket's first item, and `assign_screens` keeps `existing` screens. The prompts of the design run moved out of `prompt.py` into `ui_prompts.py`. The prompts for features and whole plans are byte for byte as before, which their snapshots check.
- **CLI and API.** `spool bug` and `spool feature` register the same commands. The routes take `kind`.
- **App.** One form for both kinds, whose fields come from `model/kinds.ts`. The choice at the top is `shared/ui/choice.tsx`, which the Open project dialog uses too. The Title keeps the focus when the dialog opens.

**A real run** on 2027-01-01 with Claude Code, `claude-opus-5-6`, in a scratch package for a library's loans, without a `CONTEXT.md`. Two places compute the fine for a late loan, both without an upper limit, and the report names neither. One attempt: 26 s, 46,522 tokens in (32,761 of them from the cache) and 2,295 out. It wrote one ticket that names both places and the same cause in each. The first item is "`Desk.give_back` for a book that is 40 days late returns 500 (5 euros), not 2000", and the next one asks for a test that fails today. Nothing was approved. The prompt wasn't changed after it, so there was no second run.

**Looked at** in a browser with a scratch daemon, at 1280 and 900 pixels: the dialog, the list with both kinds, a bug's draft plan, its ticket and its report. That found one thing, fixed: the choice took the focus that the Title had.

Not done:

- The browser had a stand-in for the Tauri bridge, so the real window wasn't looked at.
- No run with a screenshot or with approved screens in the prompt; tests cover what is sent.
- The Rust checks and tests were skipped, since no Rust file changed.

Decisions 1038–1047.
