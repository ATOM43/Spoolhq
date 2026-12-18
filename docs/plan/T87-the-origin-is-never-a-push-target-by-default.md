### T87 · The origin is never a push target by default

Opening an existing repo never makes its GitHub origin a push target, and a non-default branch is visible before any ticket merges into it. *Depends on: T43 · 2 h*

- `POST /api/repos/inspect` gains `branch_notice`: `SpoolHQ will merge tickets into <branch>` unless the checked-out branch is the one `origin/HEAD` names (read-only `git symbolic-ref --quiet refs/remotes/origin/HEAD`), or, with no `origin/HEAD`, `main` or `master`.
- The dialog no longer copies `origin` into the remote field; it shows `Origin: <url>` with **Use as push target**.
- A set remote shows `Each merged ticket will be pushed to <branch> on <owner/repo>` (the URL as given when it isn't a GitHub URL); `branch_notice` is a warning in the repo section.
- `spool init --source existing --remote <url>` prints the push line and the notice before creating.
- `docs/github.md` states that pushes use the literal `git.remote` URL, so `pushurl` and `pushInsteadOf` don't apply (documented, not changed).
- Out of scope: how `git.remote` is fetched or pushed (decisions 236, 237), the merge presets.

Done when:

- [ ] Inspecting a repo with a GitHub origin and submitting the dialog unchanged creates a project with no `git.remote`
- [ ] Choosing the remote shows the push line naming the branch and `owner/repo` (Vitest)
- [ ] Inspect reports `branch_notice` for a feature branch and none for `main`
- [ ] `docs/github.md` states that pushes use the literal URL and ignore `pushurl` / `pushInsteadOf`
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

Inspect no longer copies a GitHub `origin` into the remote field, so opening a repo to look at it can't make it a push target. The More section shows `Origin: <url>` with **Use as push target**; a set remote shows `Each merged ticket will be pushed to <branch> on <owner/repo>` (the URL as given when it doesn't parse; `main` for a template or empty repo, which start there). `POST /api/repos/inspect` gains `branch_notice` only: `SpoolHQ will merge tickets into <branch>` unless the branch is `origin/HEAD`'s, or `main`/`master` without one, read with `git symbolic-ref --quiet refs/remotes/origin/HEAD` through `run_git`; it is a warning in the repo section, remote or not. `spool init --source existing --remote` prints both lines before creating. `docs/github.md` states that pushes use the literal URL, so `pushurl` and `pushInsteadOf` don't apply; not changed (decisions 236, 237). Decisions 657, 658.

Verified against real git: fixture repos with a real `origin/HEAD` symref (set as `git clone` does) on `main`, `develop` and none, a real feature branch, and by hand a real `git clone` of a repo whose HEAD is `develop`. The dialog is checked in Vitest with a mocked daemon; the Tauri build is left to CI.
