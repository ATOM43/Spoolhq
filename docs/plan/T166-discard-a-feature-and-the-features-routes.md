### T166 · Discard a feature, and the features' routes

Left out of T142 because of its size; T143 needs both. *Depends on: T142 · 2 h*

- `spool feature discard <id> [--yes]` removes the brief's draft and all its drafts, edited ones too, after a question that says how many were edited. It never touches an approved ticket. A feature with one can't be discarded.
- It is refused when a ticket of something else depends on one of those drafts, with that ticket's id.
- Routes under `/api/projects/{name}/features` for what `spool feature` does: list, add, show, edit, plan and discard. Editing takes an ETag, and changes the title too.

Done when:

- [ ] Discarding with none, some and all drafts edited, and with an approved ticket, does what it says
- [ ] An edit with an old ETag changes nothing
- [ ] The routes give the same result and the same refusals as the CLI
- [ ] `just lint` and `just test` pass locally, and the work is pushed
