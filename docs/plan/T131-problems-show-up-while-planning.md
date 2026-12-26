### T131 · Problems show up while planning, and checks judge fairly

Real runs lost whole tickets to an item that needed a command nobody runs, to files that weren't in the repository, to a cancel that threw finished work away, and to checks that judged a rename or a lockfile too hard. *Depends on: T125, T128 · 4 h*

- A "Done when" item that names a task runner's command the project doesn't declare is asked about once, then shown as a warning.
- Tickets name the files they read and nobody creates in `inputs`; missing ones show in the draft, and a ticket without them never starts an agent.
- Finished attempts of a cancelled or discarded ticket are kept under `refs/spoolhq/kept/`, at most five per ticket.
- The test guard counts tests in JavaScript and TypeScript as it does in Python, protects Rust tests, and accepts a test that moved within the change.
- The lock command also runs when a manifest changed in a part its lockfile records, and a first `Cargo.lock` written by a build is put aside instead of costing an attempt.
- An internal error of the run loop pauses the run instead of blocking the ticket; the same one twice in a row blocks it. (added while working)
- Out of scope: fetching or creating input files, pushing kept work, other lockfiles.

Done when:

- [x] A plan whose item needs a command nobody runs is asked about once, then shows a warning
- [x] Missing input files are named before approval, and a ticket without them never starts an agent
- [x] Finished attempts of a cancelled or discarded ticket can be found and restored
- [x] A renamed test passes in every language, and a removed Rust test fails
- [x] A changed package version updates the lockfile, and a first `Cargo.lock` doesn't cost an attempt
- [x] An internal error pauses the run and uses no retry
- [x] Existing tickets and projects behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

**Commands nobody runs.** A plan or draft whose "Done when" item needs a task runner's command that isn't declared is asked about once; what stays shows as a warning. The planner's prompts name the declared commands.

**Files the user has to provide.** Tickets have `inputs`: up to 30 repository paths. Code checks that each is there, committed and not empty, without reading it or following a link out of the repository. Missing ones are at the top of the draft with **Check again**, are confirmed on Approve, and block the ticket before an agent starts.

**Kept work.** `services/git/kept.py`, `services/runs/kept.py` and `services/runloop/kept.py` keep the branch's tip as `refs/spoolhq/kept/<ticket>/<run id>` before a cancel or discard deletes the branch. The history shows the command that gets it back, `spool run kept` lists all, the last five per ticket stay, and a merge or a project deletion removes them.

**The test guard** counts tests in JavaScript and TypeScript by number, like Python, follows a test into another changed test file, and reads Rust tests with a small scanner.

**Lockfiles.** `lock_parts.py` finds changes a lockfile records besides dependencies, and `commands.lock` runs for them without approval, unless package sources or settings changed too. A `Cargo.lock` an attempt created is removed by SpoolHQ and locked properly.

**Internal errors** pause the run with the attempt `interrupted` (`crash.py`); the same one twice in a row blocks the ticket. Old attempts left `running` are read as `interrupted`.

Decisions 861–869.
