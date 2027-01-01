### T171 · A setup ticket for existing code

When a project with code has no test command, planning makes the first ticket one that adds install, lint and test for the stack that is there. Until then such a project opens (T170) but can't be planned. *Depends on: T170 · 3.5 h*

- **It uses the new stack's setup ticket and its rules** (T124), for Python, Node and Rust.
- **Code finds the languages** from the tracked manifests. An agent names only the development packages to add, and the user approves them with the plan.
- **Commands that are set stay.**
- **The ticket changes no product code.** Where the code doesn't pass the linter, the rules are switched off and listed.
- It works for a whole plan and for a feature.

Done when:

- [ ] A Python project without tests gets such a ticket, and every other ticket depends on it
- [ ] The commands count once it is merged
- [ ] A project in another language says which command to set and where
- [ ] `just lint` and `just test` pass locally, and the work is pushed
