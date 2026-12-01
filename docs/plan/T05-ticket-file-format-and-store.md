### T05 · Ticket file format and store

Tickets as markdown files people and agents can both read. *Depends on: T04 · 2.5 h*

- One file per ticket: YAML frontmatter (`id`, `title`, `phase`, `depends_on`, `status`, `estimate_h`, `review_required`, `tracker_ref`) and a body with scope and "Done when".
- Read and write back without reordering the body or losing text the user added.
- Statuses: draft, ready, running, awaiting\_approval, blocked, done.
- `orch tickets list | show | edit`, filtered by status and phase.

Done when:

- [ ] Round-trip test: reading then writing leaves every fixture file byte-identical
- [ ] The 18 tickets of the dashboard plan load from hand-written files
