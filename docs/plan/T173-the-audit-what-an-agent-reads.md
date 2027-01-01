### T173 · The audit: what an agent reads

Find what code can't measure, without reading every file. *Depends on: T151 · 3.5 h*

- **Which files**: code picks at most 40, without a model, and the same ones for the same commit. Points come from the measured findings by weight, the number of lines, how many files import it, and in how many of the last 500 commits it changed. Tests, generated, vendored and minified files don't count, nor SpoolHQ's own.
- **The run**: a part `read`, the last one of an audit, with the planner's agent, read-only, in the audit's temporary worktree. At most 60 turns, the budget per ticket, one more attempt when the answer can't be read. Without an agent, or with `--measure-only`, the measured report is kept all the same.
- **The answer**: findings about security, layers, duplicates, dead code and error handling, each with a file, a line and a quote; the structure to aim for; whether an uncertain secret looks real; what became of the earlier findings.
- **Code checks it**: a finding whose quote isn't in its file is dropped and counted. Code sets the line, the order, the ids and what is gone. No secret is kept.
- **The user decides**, in `.spoolhq/audit/choice.json` in the run data: findings to leave out, the structure to aim for, and what bothers them. Later audits keep it. An unattended run takes all.
- **Uncertain secrets** are a kind of their own, `maybe_secret`, below every certain one. The secret gate stays as it is.

Done when:

- [ ] Nothing in the repository changes
- [ ] Every finding of the agent names a place that exists
- [ ] The user can leave findings out and confirms the structure, and later audits keep both
- [ ] A certain secret stands above every uncertain one
- [ ] One measurement with and without the code map
- [ ] A full test run leaves no more than the folders of failed tests in `/tmp`
- [ ] `just lint` and `just test` pass locally, and the work is pushed
