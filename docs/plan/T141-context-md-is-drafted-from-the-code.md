### T141 · CONTEXT.md is drafted from the code

An existing project starts with a description of what it does today. *Depends on: T162 · 4 h*

- A read-only run writes the draft from the code map, README, docs and code. It describes and never plans. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- The user edits and confirms it; without a confirmed text, Add feature says what is missing. Writing it by hand stays possible.

Done when:

- [ ] A repository with code gets a draft that names its real features and commands
- [ ] Nothing in the repository runs or changes before the confirmation
- [ ] A failed run leaves an empty text to write in
- [ ] `just lint` and `just test` pass locally, and the work is pushed
