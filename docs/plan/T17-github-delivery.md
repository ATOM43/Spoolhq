### T17 · GitHub delivery

Local git first; GitHub when the project has a remote. *Depends on: T14 · 3.5 h*

- Direct mode: after a local merge, push main.
- PR mode: push the branch and open a pull request whose body holds the ticket, gate results and review verdict. The ticket waits in awaiting\_approval.
- Poll the PR: merged → pull main and mark done; changes requested → the comments start a new attempt; closed → blocked.
- The token comes from the OS keychain or an environment variable and is never written into the workspace.

Done when:

- [ ] Against a test repo: one ticket merged directly, one through a merged PR, one through a PR with requested changes
- [ ] A failed push blocks the ticket and shows the git error

## Progress

## T17 · GitHub delivery

- Step 0: git-URL templates are checked out through `run_git` (hooks and signing off) and given to Copier as a plain folder, so Copier never runs git; the answers file keeps the URL and commit. The `fastapi-react` template uses `httpx` again: `httpx2` is Pydantic's continuation, not one the HTTPX maintainers named (DECISIONS 233–234).
- `services/git/remote.py`: fetch into `refs/spoolhq/remote/<branch>`, unpushed commits, plain pushes (`moved` vs. other refusals with git's error), tags, remote branch deletion, `owner/repo` from the URL.
- `services/github/` (new): `GitHubClient` (token, API headers, 30 s timeouts, rate limits, redaction), pull requests, reviews and review comments, and the token (`SPOOLHQ_GITHUB_TOKEN`, else the OS keychain via `keyring` 25.7.0, MIT).
- `services/runloop/delivery.py`: `delivery_mode` and `Delivery` (the run loop's default integrator): fetch first, push before advancing local main, at most 3 redos when main moves; PR mode pushes `spoolhq/<id>-<slug>`, opens the PR (`pr_body.py`: escaped, capped at 60,000 characters) and waits. `polling.py`: `GitHubPoller` (every 60 s and `spool github sync`) finishes merged PRs, starts `pr_changes` attempts for requested changes and blocks closed ones. Journal states `pushed` and `pr_open`; recovery asks the remote. Run log schema 6: the run's PR number, URL and branch.
- CLI `spool secrets set github`, `spool github sync`; the PR in `spool run status`, `spool tickets show` and the run views; `POST /api/projects/{name}/github/sync`.
- Docs: new `docs/github.md`; `integration.md`, `git.md`, `project-yaml.md`, `run-loop.md`, `runs.md`, `context.md`, `templates.md`, `architecture.md`, the docs index and the README; DECISIONS 233–245.
- Tests use a local bare repository as the remote (`url.<bare>.insteadOf`) and a fake GitHub API (`httpx.MockTransport`); the opt-in test against a real repository (`SPOOLHQ_GITHUB_TEST_REPO`) was not run.
