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

- [ ] Each of the six faults has a test that failed before and passes now
- [ ] No error in a worker leaves a run `running` or a project locked
- [ ] A new run can be started after every one of them, without a restart
- [ ] An unattended run goes on past a ticket that can't start
- [ ] No conflict marker gets past the check, whatever the attempt's kind
- [ ] The three smaller faults are fixed, or shown to be none
- [ ] `just lint` and `just test` pass locally, and the work is pushed
