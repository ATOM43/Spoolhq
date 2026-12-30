### T149 · Small improvements and leftover faults

Daily use has fewer rough edges. *Depends on: T131 · 3.5 h*

- Home sorts projects by last activity, with a control to change the order.
- "Open folder" and "Open terminal" in a project use the system's own programs. The app passes only the project's name, never a path or a command.
- Long commands in the Run panel stay inside their box.
- The test guard no longer takes `.skip(` on a Rust iterator for a skipped test. An unexpected error before the worktree exists no longer leaves a run "running". Rejecting a ticket held because its acceptance cases couldn't be written no longer blocks it with "the worktree is gone".

Done when:

- [ ] Each of these has a test
- [ ] Without a known terminal the button says what is missing
- [ ] `just lint` and `just test` pass locally, and the work is pushed
