### T173 · The audit: what an agent reads

Find what code can't measure, without reading every file. *Depends on: T151 · 3.5 h*

- **Which files**: code picks at most 40, without a model, and the same ones for the same commit. Points come from the measured findings by weight, the number of lines, how many files import it, and in how many of the last 500 commits it changed. Tests, generated, vendored and minified files don't count, nor SpoolHQ's own.
- **The run**: a part `read`, the last one of an audit, with the planner's agent, read-only, in the audit's temporary worktree. At most 60 turns, the budget per ticket, one more attempt when the answer can't be read. Without an agent, or with `--measure-only`, the measured report is kept all the same.
- **The answer**: findings about security, layers, duplicates, dead code and error handling, each with a file, a line and a quote; the structure to aim for; what became of the earlier findings.
- **Code checks it**: a finding whose quote isn't in its file is dropped and counted. Code sets the line, the order, the ids and what is gone. No secret is kept.
- **The user decides**, in `.spoolhq/audit/choice.json` in the run data: findings to leave out, the structure to aim for, and what bothers them. Later audits keep it. An unattended run takes all.
- **Uncertain secrets** are a kind of their own, `maybe_secret`, below every certain one. The secret gate stays as it is.

Done when:

- [x] Nothing in the repository changes
- [x] Every finding of the agent names a place that exists
- [x] The user can leave findings out and confirms the structure, and later audits keep both
- [x] A certain secret stands above every uncertain one
- [x] One measurement with and without the code map
- [x] A full test run leaves no more than the folders of failed tests in `/tmp`
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

`spool audit run` ends with a part `read`, `spool audit leave-out` and `spool audit target` keep what the user decides, and the API has the same ([audit.md](../audit.md#what-an-agent-reads)).

- **Left out because of the size**: whether an uncertain secret looks real, now in [T174](T174-the-audit-secrets-in-gits-history.md).
- **Reused**: the planner's asking with one more attempt, its plain texts and its code map, the detached worktree, the secret scan, and the ETag of every other file.
- **Leftovers of T151**: `maybe_secret`, and a green test run that leaves no file in `/tmp` instead of 292,633.

**Real runs** on 2027-01-01 with Claude Code, `claude-opus-5-6`. The messy project has 50 files in Python and TypeScript, ten planted faults and two harmless things that look bad, written down before the first run.

| Run | Code map | Time of `read` | Weighted tokens | Kept, dropped | Planted faults found | Harmless reported |
| --- | --- | --- | --- | --- | --- | --- |
| messy project | yes | 36 s | 35,306 | 12, 0 | 10 of 10 | 0 of 2 |
| messy project | no | 39 s | 33,877 | 12, 0 | 10 of 10 | 0 of 2 |
| the same after four repairs | yes | 37 s | 35,576 | 3 new, 0 | 6 of 6 left | 0 of 2 |
| SpoolHQ's repository | yes | 142 s | 359,975 | 8, 0 | | |
| SpoolHQ's repository | no | 127 s | 431,699 | 7, 0 | | |

- **The code map made no difference** in so small a project, where the agent printed all files with two searches.
- **The two other findings** of each run were real faults that nobody planted, such as a negative number of items in an order.
- **After the repairs** the findings of the four were gone and all others kept their ids.
- **SpoolHQ's own repository** was read on 2027-01-02, at `3f1433b`. Two runs before that were cut off by the time limit of the script that started them, so there were seven real runs, two more than planned, which the user agreed to. Both audits took over 10 minutes, mostly for the project's install, lint and tests.
- **All 15 findings there held** when they were checked by reading the code; none was reproduced. Two were in both runs, so they are 13 faults: 11 in error handling, 2 duplicates, no security. Both runs keep the structure.
- **With the map** the agent opened 39 files instead of 48 and used 17% fewer weighted tokens, but took 15 s longer. One run each, and mostly different findings, so that proves little.
- **Claude Code counted 70 turns** in the run without the map, though it was started with a limit of 60. Why wasn't looked into.

Not done:

- The Rust tests were skipped, since no Rust file changed.
- macOS and Windows weren't tried; the next nightly run shows them.

Decisions 1069–1080.
