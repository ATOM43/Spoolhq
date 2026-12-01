### T54 · Gate feedback the implementer can act on

A retry sees every error it has to fix, the block reason names every failing gate, and each attempt keeps the prompt it was sent. *Depends on: — · 3 h*

- `build_excerpt` keeps a log within 25% of its 8,000-character budget whole; each gate gets its own budget.
- When it has to cut: every diagnostic whole first (ruff's `-->` location and source context count as part of it), then the head, then the tail; only other lines are cut, marked `[… N lines cut …]`.
- `_priority` recognises ruff, mypy, eslint, tsc and pytest diagnostics by their structure.
- Diagnostics that don't fit are counted in a last line with the full log's path; every excerpt ends with that path, relative to the workspace.
- The block reason lists every failing gate in run order: `gates failed after 3 retries: just lint, test guard`.
- The rendered prompt is written to the attempt's `prompt.md`, with its SHA-256 on the attempt row.

Done when:

- [ ] Plan.md lists T54, T55, T56 and T57, with consistent table, totals, critical path and roadmap
- [ ] T25 and T53 are unchanged in Plan.md
- [ ] A log within 25% of the budget is never cut
- [ ] A cut excerpt contains every diagnostic that fits, whole, before any head or tail filler
- [ ] `_priority` recognises ruff, mypy, eslint, tsc and pytest diagnostics
- [ ] An over-budget excerpt names how many errors were dropped and where the full log is
- [ ] The block reason names every failing gate, in run order
- [ ] Each attempt stores its rendered prompt and a matching SHA-256
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
