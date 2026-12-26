### T131 · Problems show up while planning, and checks judge fairly

Real runs lost whole tickets to an item that needed a command nobody runs, to files that weren't in the repository, to a cancel that threw finished work away, and to checks that judged a rename or a lockfile too hard. *Depends on: T125, T128 · 4 h*

- A "Done when" item that names a task runner's command the project doesn't declare is asked about once, then shown as a warning.
- Tickets name the files they read and nobody creates in `inputs`; missing ones show in the draft, and a ticket without them never starts an agent.
- Finished attempts of a cancelled or discarded ticket are kept under `refs/spoolhq/kept/`, at most five per ticket.
- The test guard counts tests in JavaScript and TypeScript as it does in Python, protects Rust tests, and accepts a test that moved within the change.
- The lock command also runs when a manifest changed in a part its lockfile records, and a first `Cargo.lock` written by a build is put aside instead of costing an attempt.
- Out of scope: fetching or creating input files, pushing kept work, other lockfiles.

Done when:

- [ ] A plan whose item needs a command nobody runs is asked about once, then shows a warning
- [ ] Missing input files are named before approval, and a ticket without them never starts an agent
- [ ] Finished attempts of a cancelled or discarded ticket can be found and restored
- [ ] A renamed test passes in every language, and a removed Rust test fails
- [ ] A changed package version updates the lockfile, and a first `Cargo.lock` doesn't cost an attempt
- [ ] Existing tickets and projects behave as before
- [ ] `just lint` and `just test` pass locally, and the work is pushed
