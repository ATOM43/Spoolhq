### T146 · A bug ticket proves the bug

A fixed bug was really there, and stays fixed. *Depends on: T145 · 4 h*

- A gate takes the test files from the branch, puts them on the commit the branch started from, and runs the test command there: it must fail. On the branch it must pass. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- The reviewer sees the failing output, since a test that can't be built there proves nothing.
- A bug that no test can show needs a stated reason, which the reviewer judges.

Done when:

- [ ] A test that passes without the fix is sent back
- [ ] One that fails before and passes after goes on
- [ ] The main checkout and its data stay untouched
- [ ] `just lint` and `just test` pass locally, and the work is pushed
