### T110 · A repo's origin is never a push target by default

Pushing is an explicit choice, the app and the CLI say in plain words what is pushed where, and a `pushurl` guard is respected. *Depends on: T17, T43 · 3 h*

- The New project dialog never fills the push target: it says `This repo's origin is <owner>/<repo>.` with **Push to origin**, or that the repo blocks pushing there. A value from the button is cleared when the repo or source changes; a typed one stays.
- One line next to Create, visible with More collapsed, says where merged tickets go for the remote, branch and merge preset. `spool init` prints it after creating; the project's Settings tab shows it.
- `push_guard` in `services/git/remote.py` finds a remote for the same GitHub repository whose `pushurl` values all point elsewhere. Creation refuses such a `git_remote` (422), integration blocks before the fetch, and every push, tag push and branch deletion checks again.
- `POST /api/repos/inspect` gains `origin_push_blocked` and never returns a login in `origin`.
- A saved `git.remote` is shown, never changed.
- Out of scope: an override setting; SSH host aliases, which aren't recognised as GitHub.

Done when:

- [ ] Creating a project from a repo with a GitHub origin pushes nothing unless the user sets a remote, in the app and the CLI
- [ ] The dialog says what will be pushed where, with More collapsed
- [ ] A `pushurl` guard is respected at creation and before every remote write
- [ ] No message, response or log shows credentials from a git URL
- [ ] Existing projects keep their remote and show it in Settings
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

T87 had already removed the origin pre-fill and offered the origin with **Use as push target**, so this ticket changed the wording, moved the push line out of More, made it follow the merge preset, and added the guard T87 had only documented as missing.

- Guard: `push_guard(repo, url)` reads every raw `remote.<name>.url` and `.pushurl` with `git config --null --get-regexp`; `check_push` raises `PushBlockedError` (a `GitError`) naming the remote and `owner/repo` only. `_push` in `remote.py` is the only `git push` in the daemon and calls it first, so the direct push, the PR branch, `pr_changes`, tags and branch deletion can't skip it. `Delivery._prepare` checks before the fetch and `check_request` before the job. Exit 1 of `git config` is "no guard"; any other failure is an error.
- The guard reads more spellings than `git.remote` accepts (a login, `ssh://`, a port, no `.git`, a trailing slash), since missing one would push past it.
- Logins: inspect strips one from `origin`, and `trim_stderr` strips one from any http(s) URL git prints.
- App: `entities/project` holds the sentence (`deliveryText`), the line (`DeliveryLine`) and `deliveryOf`, which reads a `project.yaml`'s merge policy as the preset it behaves like. A bad or refused remote shows its error in place of the line, also with More collapsed.
- `docs/github.md` said `pushInsteadOf` doesn't apply to a push by URL; git does apply it (checked with git 2.56), so that is corrected.
- Tests: the guard table and the spellings, every write refusing on its own, a guard present at the start and one added between the fetch and the push, `pr_changes` and a merged pull request under a guard, creation through the service and `spool init` followed by a merge with the remote's refs unchanged, logins absent from responses and logs, and the dialog and Settings lines. With the pre-fill put back 16 dialog tests fail; with the guard off 10 daemon tests fail. The remote is a local bare repository and the dialog's daemon is mocked; the app itself wasn't opened.
- Decisions 723–725.
