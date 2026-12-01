### T17 · GitHub delivery

Local git first; GitHub when the project has a remote. *Depends on: T14 · 3.5 h*

- Direct mode: after a local merge, push main.
- PR mode: push the branch and open a pull request whose body holds the ticket, gate results and review verdict. The ticket waits in awaiting\_approval.
- Poll the PR: merged → pull main and mark done; changes requested → the comments start a new attempt; closed → blocked.
- The token comes from the OS keychain or an environment variable and is never written into the workspace.

Done when:

- [ ] Against a test repo: one ticket merged directly, one through a merged PR, one through a PR with requested changes
- [ ] A failed push blocks the ticket and shows the git error
