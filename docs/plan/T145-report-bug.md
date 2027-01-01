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

- [ ] A report becomes a draft ticket that states the expected behaviour in its first item
- [ ] A missing expectation is asked for
- [ ] The ticket names the cause, shown by a real run
- [ ] The ticket links to the report, and the report can be read from it
- [ ] Features work as before, prompts included
- [ ] `CONTEXT.md` isn't changed
- [ ] `just lint` and `just test` pass locally, and the work is pushed
