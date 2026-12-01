### T08 · Git workspace manager

A clean, disposable working copy per attempt. *Depends on: T04 · 2.5 h*

- Refuse to start when the main repo has uncommitted changes, and list the files.
- One worktree per attempt from the latest default branch, on `feat/T04-<slug>`, under `~/.orch/worktrees/<project>/`.
- Every git call as an argument list, never through a shell; ticket text can contain anything.
- Teardown always runs; on startup, worktrees left by a crash are listed and pruned.

Done when:

- [ ] Tests on a temporary repo: create, commit, teardown, and recovery after a simulated crash
- [ ] A ticket title containing quotes and `;` produces a valid branch name
