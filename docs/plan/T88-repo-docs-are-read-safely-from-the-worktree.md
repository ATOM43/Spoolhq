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
