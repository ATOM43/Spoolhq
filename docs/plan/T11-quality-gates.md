### T11 · Quality gates

Deterministic checks that run before any review. *Depends on: T04 · 2 h*

- Run the project's `install`, `lint` and `test` commands in the worktree, each with a timeout.
- A structured result per command: pass or fail, duration, trimmed output that keeps the failing part.
- A "Done when" line can name a command (`` `just test` passes ``); the gate checks it, not the reviewer.
- Gates are code, not an agent: the same input always gives the same result.

Done when:

- [ ] Tests: a failing test, a lint error and a timeout each give the right structured result
- [ ] 50,000 lines of output are trimmed but keep the first failure
