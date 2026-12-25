### T124 · A stack without a template

When no template fits, the plan names the stack, and its first ticket sets the project up. *Depends on: T123 · 3 h*

- Fixed `just` commands, the same for every stack.
- One setup ticket that every other ticket depends on.
- A repository that can't be installed yet doesn't block that ticket.
- Approving the plan approves the dependencies it shows.

Done when:

- [x] An empty project without a fitting template can be planned, approved and run
- [x] The stack and its dependencies are shown with the draft, before anything is applied
- [x] The setup ticket can merge without a person in unattended mode when it uses only approved dependencies
- [x] A dependency that isn't in the plan still asks a person
- [x] The setup ticket's rules never apply to any other ticket
- [x] For an unsupported language, or a missing program, the message says what to do
- [x] Existing projects and template projects behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- Daemon: `services/stack/new_stack.py` (the answer's second form, the programs, the fixed commands and the setup ticket's scope) and `setup.py` (`setup.json`); `services/planner/setup.py` (the rules around the setup ticket, checked on the answer and at approval); `services/runloop/setup.py` (what the plan approves, and the protected paths it covers), used by `preinstall.py`, `locking.py`, `approval.py`, `acceptance.py` and `prompting.py`.
- Fixed from T123: a workspace's `prompts/stack.md.j2` is no longer loaded.
- Desktop: the draft banner and the approve dialog show a new stack with its dependencies.
- Tried with the fake runner's new scenario `new-stack`, the real `just` and `uv`, and an unattended `run all`: T01 skipped install, was locked and merged with nobody asked, and T02 started with a normal install. T02 and T03 then stopped, because the canned plan's items name no value and the canned change does nothing for T03.
- Settled where the ticket was silent: the plan approves nothing for more files than the ticket lists, and reads more places a manifest can declare a package in (790); `[tool.uv]` keys are allowed by name, so a new one asks; a declined dependency takes its whole manifest off the branch; an edited setup draft stays the setup ticket when planning again (789); no new ticket gets the setup ticket's id.
- Known limits: only the reviewer reads the new justfile (791). Whether a package's name is the one the user means isn't checked: the user sees the list, not what each package is.
- Decisions 788 to 791.
