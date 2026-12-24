### T111 · The design run starts from the existing UI

In a repo that already has a UI, the design run describes what is there first, so new screens join it instead of replacing it. *Depends on: T103 · 3 h*

- The design run lists the current screens, with their routes and source files, before it adds or changes any.
- A re-plan compares the old spec with the code.

Done when:

- [ ] In a repo with a UI, the current screens are listed with their real routes and source files
- [ ] A source file that doesn't exist is an error
- [ ] A new screen names the screen that leads to it
- [ ] A UI fix gives no new screens
- [ ] A re-plan lists where the old spec and the code differ
- [ ] Lint and tests pass, and CI is green on Linux
