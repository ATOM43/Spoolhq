### T88 · Repo docs are read safely, from the worktree

The prompt's `CLAUDE.md`, `PROGRESS.md` and `DECISIONS.md` are the ticket's committed text, read without following a symlink and capped at 1 MB. *Depends on: T10 · 1.5 h*

- One safe reader, `core/repo_files.read_repo_text`, shared by inspect and `read_repo_docs`: it skips symlinks and reads at most 1,000,000 bytes.
- A skipped or capped file adds a note to `RepoDocs.notes`, rendered at the end of its prompt block and listed in `RenderedPrompt.cuts`.
- A decisions area path is refused when it or any folder below the repo root is a symlink; it keeps its index line and joins the one warning.
- A run reads the docs from `ctx.worktree.path`; `spool prompt show` keeps the checkout.
- `docs/context.md` describes the source, the symlink rule and the cap.

Done when:

- [ ] A committed `CLAUDE.md` symlinked outside the repo puts none of that file's content in `spool prompt show`, and the skip is noted
- [ ] A git-ignored `CLAUDE.md` in the checkout is absent from a run's implementer prompt
- [ ] A 5 MB `DECISIONS.md` is capped at 1 MB, with a note
- [ ] The existing context golden snapshots pass unrewritten
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

The prompt's repo docs no longer follow symlinks or read the user's checkout during a run. `core/repo_files.read_repo_text` (moved from inspect, which now calls it; `core/` because `services.creation` and `services.context` may not import each other) skips a symlink and reads at most 1,000,000 bytes. `read_repo_docs` uses it for all three files; a skip or a cut adds `RepoDocs.notes`, rendered at the end of the block and in `RenderedPrompt.cuts` (so `spool prompt show` prints it; a run records it in the prompt text it logs). The template draws the fence only when there is text, so a skipped file's block is just its note; the golden snapshots pass unrewritten. An area path is refused when it or any folder below the repo root is a symlink. `implementer_prompt` reads from `ctx.worktree.path`; `spool prompt show` keeps the checkout. Decision 659.

Verified against real files: a committed symlink to a file outside the repo (`git add` with `core.symlinks=true`), a 5 MB file, symlinked area files and folders, and real run worktrees through the run loop with a fake agent (a git-ignored `CLAUDE.md`, and checkout edits made while attempt 1 ran). All seven new tests fail on the old code. `/etc/passwd` isn't a `.md` path, so it was never an index line; the test uses `/etc/passwd.md`.
