### T64 · The same notes layout in managed projects

Projects SpoolHQ manages get the layout T63 gave SpoolHQ's own repository: each ticket's full note in its own file, `PROGRESS.md` five short entries, nothing archived. *Depends on: — · 2 h*

- The run note gains a required `summary` of at most 80 words next to its full `progress` text; a missing or over-long summary goes back to the implementer as a retry naming the limit and the count, and the implementer prompt asks for both.
- At merge, `services/notes/write.py` writes the full note to `docs/progress/T<NN>.md` (the ticket id checked before it becomes a path) and the summary as the newest `PROGRESS.md` entry between the `spoolhq:recent` markers; a sixth entry deletes the oldest. `docs/progress-archive.md` is never read or written again.
- The fastapi-react template starts with the summary heading and empty markers, `docs/progress/.gitkeep`, no archive, and a `CLAUDE.md` rule for the layout.
- The notes check fails, naming the entry, on a sixth entry, an entry over 80 words and an entry whose ticket has no `docs/progress/T<NN>.md`; an existing archive is ignored.
- No conversion from recent-plus-archive; T46's conversion of flat projects is unchanged.

Done when:

- [ ] A merge writes the full note to `docs/progress/T<NN>.md` and an 80-word-or-less summary to `PROGRESS.md`
- [ ] A sixth entry deletes the oldest; nothing is ever archived
- [ ] An over-long or missing summary returns to the implementer as a retry naming the limit
- [ ] The generated ticket prompt tells the agent to write both the full note and the summary
- [ ] A fresh fastapi-react project starts on the new layout and passes its contract check and the notes check
- [ ] The notes check fails on a sixth entry, an over-long entry, and an entry whose ticket has no progress file
- [ ] A project with an existing archive file still passes, and that file is untouched
- [ ] T46's flat-project conversion is unchanged
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

