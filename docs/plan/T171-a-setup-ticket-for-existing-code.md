### T171 · A setup ticket for existing code

When a project with code has no test command, planning makes the first ticket one that adds install, lint and test for the stack that is there. Until then such a project opens (T170) but can't be planned. *Depends on: T170 · 3.5 h*

- **It uses the new stack's setup ticket and its rules** (T124), for Python, Node and Rust, and for a plan of the whole product and for a feature.
- **Code finds the stack** from the tracked files, without running anything. With Poetry, another language or two package managers, planning is refused with the reason and the way to Settings.
- **One read-only agent run names only the development packages to add**: a test runner and a linter, where none is there. The user approves them with the plan.
- **The commands are `just install`, `just lint`, `just test` and `just lock`.** One that is set stays, and there is no format command.
- **The ticket changes no product code and no existing test.** A linter rule that the code doesn't pass is switched off, a test that failed before is left out by its name, each with a comment.
- **The run compares with the default branch**: what was declared before asks nobody, an approved package with an exact version neither, and everything else waits for a person.
- The app shows the setup ticket, its packages and, in Settings, which commands wait for it.

Done when:

- [x] A Python project with code and no test command gets a plan whose first ticket sets the commands up, and every other ticket depends on it
- [x] The same for Node and Rust, shown by tests
- [x] The commands are set when the plan is approved, as for a new stack
- [x] A real setup ticket was merged, changed no product code, and `just lint` and `just test` pass in the scratch project
- [x] No package gets in without the user's approval, and old ones ask nobody
- [x] A project that can't be set up says why and where to set the command
- [x] An empty repository works as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

What a new stack has, existing code now has too: one `stack.json`, one check at the approval, one `setup.json` (with `existing: true`) and one set of rules in the run. `services/stack/existing.py` finds the languages, package managers and missing commands in the default branch's last commit. `packages.py` has the agent name the missing test runner and linter. `asking.py` holds the two attempts and the budget for both kinds of question. `services/projects/manifests.py` reads what a manifest declares; planning and the run share it.

- **Run:** `runloop/setup.py` compares with the default branch for this ticket. Only new, changed and removed packages and settings count. A new stack's rules and prompts are as before.
- **API:** `ProjectDetail.setup_refusal` and `waiting_commands`, and `existing` in the plan's stack. The planning step is called `setup`.
- **App:** the banner and the approve dialog say what the setup ticket adds, Settings says which commands wait for it, and the bar for failing commands stays out of Settings and shows at most 12 lines.
- **Fixed on the way:** an old `setup.json` made a later plan's stack look approved already.

**Two real runs** on Claude Code with `claude-opus-5-6`, on a small Python package with an unpinned `rich`, an unused import and a failing test:

1. Blocked after three attempts (58,301 weighted tokens). Locking, install and lint worked, but the planner had written "skip or deselect 0 tests" into the ticket, against the scope that SpoolHQ adds. The planner's prompt now states the two rules for what fails already.
2. Planned in 30 s, then merged on the first attempt in 43 s with 46,020 weighted tokens and no person. It left out one test by its name and one linter rule in one file, and changed no product code. `just lint` and `just test` pass in the project.

Node and Rust are covered by tests only. The app was checked by its tests, not in a browser.

Decisions 1009–1021.

**Leftovers, done with T172 (2027-01-01).** The reviewer of such a ticket reports each test that is left out because it failed before as `breaks` with the weight `edge`, so after the merge it is under Follow-ups. The planner sees the lines that SpoolHQ adds to the ticket in `<added_scope>`, and its own scope holds only what is special about the project. No real model run checked the two new texts. Decisions 1022 and 1023.
