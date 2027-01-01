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

- [ ] A Python project with code and no test command gets a plan whose first ticket sets the commands up, and every other ticket depends on it
- [ ] The same for Node and Rust, shown by tests
- [ ] The commands are set when the plan is approved, as for a new stack
- [ ] A real setup ticket was merged, changed no product code, and `just lint` and `just test` pass in the scratch project
- [ ] No package gets in without the user's approval, and old ones ask nobody
- [ ] A project that can't be set up says why and where to set the command
- [ ] An empty repository works as before
- [ ] `just lint` and `just test` pass locally, and the work is pushed
