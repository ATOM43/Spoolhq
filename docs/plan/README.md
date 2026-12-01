# SpoolHQ's own ticket plan

[Plan.md](../../Plan.md) is the index: overview, roadmap, the ticket table, totals, critical path, phases, later phases and standing notes. Each ticket's detail is one file here, `T<NN>-<slug>.md`, linked from its ID in the table.

**Adding a ticket**: one new file here plus one row in Plan.md's table (and the stated ticket count and hours, which `just lint` checks). Take the next unused number. The slug is a kebab-case form of the title and is cosmetic: files match rows on the `T<NN>` prefix alone, so retitling a ticket never forces a rename.

**Working a ticket**: edit only your own ticket's file and its row. Never touch another ticket's file.

A ticket file holds, in order:

```markdown
### T<NN> · Title

One-line purpose. *Depends on: T01, T02 · 2.5 h*

- Scope bullet.

Done when:

- [ ] Checklist item
```

Use `—` for no dependencies. The estimate must equal the row's `Est.` column.

`just lint` runs `scripts/check_plan.py`, which fails, naming the ID, when a row has no file or a file no row, two files share a prefix or an ID is listed twice, a row does not link to its file, a file's estimate differs from its row, the stated ticket count or hours differ from the table, the critical path or a Depends on cell names an ID with no row, or a file is missing its heading, purpose line, Depends on · estimate line, scope bullets or Done when checklist.
