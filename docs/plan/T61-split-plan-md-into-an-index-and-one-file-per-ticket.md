### T61 · Split Plan.md into an index and one file per ticket

Plan.md becomes a short index and each ticket's detail moves to its own file under `docs/plan/`, with a lint check keeping the two in step. *Depends on: — · 3 h*

- Each ticket section moves verbatim to `docs/plan/T<NN>-<slug>.md`; files match rows on the `T<NN>` prefix alone, so the slug is cosmetic. A throwaway script outside the repo proves every file matches its old section byte for byte.
- Plan.md keeps the intro, roadmap, ticket table (each ID links to its file), totals, critical path, milestones, later phases and standing notes; nothing per-ticket.
- `scripts/check_plan.py`, run by `just lint`, fails naming the ID on: a row without a file or a file without a row; a duplicate prefix or row; a file estimate that differs from its row; a stated count or total that differs from the table; an unknown ID in the critical path or a Depends on cell; a file missing its purpose, Depends on · estimate line, scope or Done when.
- CLAUDE.md and the plan-format docs say adding a ticket means one new file plus one row, and a ticket edits only its own file.
- No ticket text is reworded, reformatted or re-ordered.

Done when:

- [ ] Plan.md is an index only, with no per-ticket detail left in it
- [ ] Every ticket has a docs/plan/T<NN>-<slug>.md whose body matches its old section byte for byte
- [ ] Each table row's ID links to its file
- [ ] check_plan.py runs in just lint and fails on each inconsistency listed above
- [ ] Plan.md lists T61 and T62, with consistent table, totals, critical path and roadmap
- [ ] CLAUDE.md and the plan-format docs tell a future session to edit only its own ticket file plus one row
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
