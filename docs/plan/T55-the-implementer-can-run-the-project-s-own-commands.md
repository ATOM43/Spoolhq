### T55 · The implementer can run the project's own commands

The implementer can run the project's install, lint and test commands in the worktree. *Depends on: — · 2.5 h*

- Install runs once in a fresh worktree before the first implement.
- The sandboxed agent gets a writable cache directory outside the repo and fail-fast offline settings; the network stays disabled.
- A contract check asserts each backend can run the lint command.

Done when:

- [ ] A fresh worktree is installed before the first implement
- [ ] A failing install blocks the ticket rather than being retried
- [ ] Every installed backend can run the project's lint command and get a real exit code
- [ ] The implementer's network is still disabled (asserted by a test)
- [ ] The implementer prompt names the commands it can run
