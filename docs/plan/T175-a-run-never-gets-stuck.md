### T175 · A run never gets stuck

No error in SpoolHQ leaves a run `running` without a worker or a project locked. *Depends on: T173 · 3 h*

Where this comes from: the audit of T173 read SpoolHQ's own code at `ce8e62a` and found 13 faults. Six are about runs, and a second reader confirmed them:

1. `inputs._start_over`: `begun()` runs after the `try` that releases the lock. When it raises, the lock stays taken and the run stays `running` without a worker.
2. `worker.work`: an unexpected error while a ticket starts, such as a git timeout, is only logged. The run stays `running`.
3. `worker._end`: one `try` holds cleaning up and recording. When the worktree can't be removed, the state is never recorded.
4. `worker.work`, in `finally`: the summary comes before `_release`. When it raises, the lock is never released, and many tickets or long reasons can make it too large.
5. `worker._following`: a whole unattended run ends at a ticket that is held or blocked while it starts.
6. `machine.implement_step`: conflict markers are looked for only in an attempt of the kind `conflict_retry`, not in the one after an unblock.

Scope:

- **A test first** for each of the six, which fails on today's code.
- **The rule**: when a worker ends and the daemon isn't shutting down, the run is not `running` and its ticket's status fits to it, the run lock and the place in `_active` are free unless the run is paused, and the reason can be seen in the app. One place checks this at the very end of `work` and puts right what isn't so, with the reason "SpoolHQ couldn't finish this run: …". Each step is tried on its own. When even the run log can't be written, the lock is released all the same, and the recovery at the next start does the rest.
- **An unexpected error while a ticket starts** is treated like one in the middle: the run is paused with the same words, and the same error twice in a row blocks the ticket. This holds for the first ticket of a run and for a later one. Resuming starts the ticket from the beginning. An unattended run doesn't go on after it.
- **`_end` records first and cleans up after**, in the order that a restart can recover from. When cleaning up fails, the run keeps its right state, a line in the run says what is left and where, and the next run of the ticket removes it. A worktree that can't be removed never makes a merged ticket look unfinished.
- **The note of an unblock** has at most 20,000 characters, in the app, the API, the CLI and the queue. When starting over fails, the run and the ticket go back to what they were.
- **The summary of an unattended run** always fits: reasons are shortened first, then tickets that are done are counted instead of listed, then the others from the end, with "and 12 more". When it still can't be written, the run ends all the same.
- **An unattended run goes on** when a ticket is held or blocked while it starts. An attended one ends there. A ticket that was tried once isn't picked again in the same run.
- **Conflict markers**: git is asked at the start of every attempt whether the worktree is in the middle of a merge. Then the files with conflicts are checked as for a conflict retry.
- **Three smaller faults** of the same reports: two API calls that answer a bare 500, the pull request review that can be skipped, and the token usage that is recorded too high for acceptance cases. What was recorded before isn't changed.
- **More of the same kind**: every place in `services/runloop` that takes the run lock, sets a run to `running` or starts a worker, and the jobs for planning, describing, auditing, drafting and checking commands. The same fault is fixed where that takes a few lines; anything bigger is listed in the report.
- The two pieces of duplicated code stay. No change of the database, no new dependency, and nothing merges that wouldn't merge today.

Done when:

- [x] Each of the six faults has a test that failed before and passes now
- [x] No error in a worker leaves a run `running` or a project locked
- [x] A new run can be started after every one of them, without a restart
- [x] An unattended run goes on past a ticket that can't start
- [x] No conflict marker gets past the check, whatever the attempt's kind
- [x] The three smaller faults are fixed, or shown to be none
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Each of the six faults had a test that failed on the old code first. In the test for the sixth, the old code merged the conflict markers into the test project's `main`.

- **The end of a worker** is `runloop/finishing.py`. It looks at the run log, the ticket files and the lock, and puts right what doesn't fit, each step on its own. `standing.py` has what both the end and a failed start need, `starting.py` is the start of a ticket, moved out of `loop.py` (496 lines before, under 400 now), and `conflicts.py` has the check for markers.
- **The test of every call** (`test_every_call.py`) compiles `work`, `_end`, `_following` and `_start_over` again with each call going through a trap. It lets each fail once with four kinds of error, attended and unattended, and also cancels and stops at each. A test makes sure that the scenarios reach every call, so a new one is covered or the test fails.
- **Found on the way and fixed:** an error right after a merge paused the run, and the resume then said that the worktree was gone, though the work was merged. A resume now finishes it. What was left of a pull request's old worktree could be used for the next attempt with files missing. A description whose thread couldn't start made the project look busy until the restart, and a command check did the same.
- **The three smaller faults** were real. `run/kept` answered a bare 500 for an unknown project, and so did a note over 64 KiB. A review whose attempt couldn't start was never answered. Cache reads of acceptance cases counted in full instead of a tenth.
- **The size of an event** went from 64 to 128 KiB, since 20,000 characters can need 120,000 bytes.

No model ran. Decisions 1081–1090.
