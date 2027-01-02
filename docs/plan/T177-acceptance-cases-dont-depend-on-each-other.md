### T177 · Acceptance cases don't depend on each other

Every acceptance case starts with a freshly started app and an empty data directory, and no gate fails for a file that the implementer may not change. *Depends on: T96, T95 · 3 h*

Where this comes from: a real run was blocked by two faults of SpoolHQ. All HTTP cases of a ticket ran against one app and one data directory, and no prompt said so. The agent wrote every case as if it started empty, and 14 could never pass. The resolver then made the cases depend on what earlier ones left behind. Its repair grew the case file from 570 to 580 lines, and the file-size gate failed every further attempt for a file that the implementer may not change.

Scope:

- **Every case starts clean.** An HTTP case gets a newly started app with its own port and a new, empty `SPOOLHQ_DATA_DIR`, unless the running app has only had `GET`, `HEAD` or `OPTIONS` so far. Every command case gets an empty directory of its own. The order of the cases, the log and the results stays.
- **Nothing is left** of one app before the next starts, nor after a failure, a timeout or a cancel. An app that can't start or keeps its port fails the gate and isn't started again; the cases left say "not run" and why.
- **One time limit** for all cases. Its message says how often the app was started and how long that took.
- **The prompts** of the writer of the cases and of the resolver say how a case starts.
- **The file-size gate** leaves out what `guards.off_limits` lists. The audit's long files leave out `gates.acceptance_dir` and `.spoolhq/`. The secret scan and the test guard stay.
- Out of scope: rewriting existing case files. One whose cases rely on each other now fails, and the resolver or the user repairs it.

Done when:

- [x] No acceptance case sees what another one did, whatever their order
- [x] Cases that only read share one started app
- [x] The writer of the cases and the resolver are told how a case starts
- [x] The file-size gate never fails for a file that the implementer may not change
- [x] Nothing that the gate started is left after a failure, a timeout or a cancel
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

`_sharing` in `gates/acceptance.py` splits the HTTP cases, in their order, by the app they run against: an app takes cases until one of them has a `POST`, `PUT`, `PATCH` or `DELETE`. Each group runs in its own `fresh_data_dir` with its own port. The process tree, the port check and the removal of the directory are the ones from before, now once per start. Once an app can't start or be stopped, or the time is up, the groups left are only marked as not run. The matching of values moved to `gates/matching.py`, since the file would have had over 500 lines.

- **Found on the way and fixed:** a cancel in the middle of a command case left its process running.
- **The output** no longer names one data directory, since there are many. It says that each start and each command case had its own. Each start has a line with its first case in `acceptance-start.log`.
- **The prompt's example of `select`** read a reader that nobody had created. It now creates the reader first.
- **The file-size gate** asks `off_limits` for the merge base and leaves those files out. The guards already refuse a change of them.

**Measured** with a new `fastapi-react` project, without a sandbox, the same ten cases before and after: ten that read took 1.8 s and now 1.9 s, five that read and five that write 1.7 s and now 9.3 s, ten that write 1.9 s and now 18.1 s. So a start costs about 1.8 s, and 50 cases that all write would take about 90 s of the 300 s.

**Not checked:** whether a real model follows the new rule. The one try ended at the account's usage limit before it wrote a case. Decisions 1092 and 1093.
