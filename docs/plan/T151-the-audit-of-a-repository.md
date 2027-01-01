### T151 · The audit: what code measures

Know what is wrong before changing anything, as far as code can measure it. *Depends on: T141, T164 · 3 h*

- No model is asked. One audit looks at the last commit of the default branch, in a temporary detached worktree. It never looks at the checkout and never changes it.
- Seven parts, in this order: files, secrets, import cycles, install, lint, tests, coverage. Each is `measured`, `not_measured` or `failed`, with the reason, and one that fails never stops the others. The commands run as gates do, and only once they are confirmed.
- A finding has an id that stays the same in the next audit, a kind, a weight fixed by its kind, a file and a line or none, and one sentence. A secret's value is never kept, printed or logged. At most 500 are kept.
- The report is `.spoolhq/audit/<number>.json` in the run data, never in the repository. The last 10 are kept. Reading one compares it with the one before: new, gone, left, and not looked at.
- A job in the daemon, recorded as a run of the kind `audit`, with a CLI and an API. What an agent reads is T173, the secrets in git's history are T174, and the app's part is T155.

Done when:

- [x] Nothing in the repository changes
- [x] Measured findings are the same in two runs
- [x] The next audit says what is new, gone and left
- [x] No secret's value is kept or shown anywhere
- [x] A part that can't be measured says why and stops nothing
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

`spool audit run`, `spool audit show` and three routes measure the last commit of the default branch in a temporary worktree and compare it with the audit before ([audit.md](../audit.md)).

- **Left out because of the size**: the secrets in git's history, now [T174](T174-the-audit-secrets-in-gits-history.md). The change is still about 1,640 lines without tests, docs and generated files, over the 1,200 that the ticket names.
- **Reused**: the gates' runner, size limit, secret scan, coverage reader and test names; the command check's worktree; the hold that already refuses everything else on a project. New in the gates is only reading which files a linter names.
- **Import cycles** needed a raw graph of their own, since the map's is undirected ([codegraph.md](../codegraph.md#imports-for-the-audit)).

**Real runs** on 2027-01-01, without a model. A clone of this repository at `15240ba` (1,716 files, 260,609 lines), twice: the same 134 findings and numbers both times, and the clone unchanged.

| Part | Time | Result |
| --- | --- | --- |
| files | 0.1 s | 56 files over 500 lines |
| secrets | 0.6 s | 92 hits, 76 findings |
| cycles | 16 s | 3,916 imports, 1 group: `runloop/inputs.py` and `queue.py` |
| install | 7 s | passed |
| lint | 12 s | passed |
| tests | 184 and 194 s | failed, and no test named |
| coverage | none | not measured, since the tests didn't pass |

- **None of the 92 is a real secret**: made-up keys in tests, names of variables, addresses and regular expressions. Nor are the 11 in the history, which a version with that part found.
- **The 56 long files** are mostly tests, which this repository's own check exempts. `gates.max_file_lines_exempt` does the same for the audit.
- **The tests fail only in the gates' sandbox**: 24 need the network or a sandbox of their own. Outside of it all pass. Pytest's `-rs` in the recipe replaces the list of failed tests, so none is named.

A small messy project had a finding of every kind over four commits. Fixed ones were gone, new ones new, and lint was "not looked at" when the install broke.

Not done:

- The Rust tests were skipped, since no Rust file changed.
- macOS and Windows weren't tried; the next nightly run shows them.

Decisions 1058–1068.
