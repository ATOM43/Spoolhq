### T43 · Existing repo onboarding

Make an existing repo quick to set up. *Depends on: T42 · 2.5 h*

- A read-only `POST /api/repos/inspect`: branch, clean state, GitHub origin, commands detected from a justfile, Makefile, `package.json` or `pyproject.toml`, agent settings found, missing notes files.
- The dialog pre-fills the commands and the remote, and shows notices for agent settings and Graphify.
- A failing baseline reads "Your tests fail before any change", with the output.
- `PROGRESS.md` and `DECISIONS.md` are created on the first merge only when missing; `CLAUDE.md` is never written.
- A push rejected by branch protection gives a fixed message.
- Ticket ids are never reused (also counting git tags and the run log) and are assigned under a lock shared by the CLI and the daemon.
- The starter spec counts as no spec for Run next.

Done when:

- [ ] Commands are pre-filled for a justfile, an npm and a Python fixture repo
- [ ] A failing baseline is reported as the repo's own failure
- [ ] Ticket numbers are never reused, even across the CLI and the app
