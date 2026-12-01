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

## Progress

## T64 · The same notes layout in managed projects

- CI first: main's T63 runs were green; nothing to fix.
- Plan: T64 added (Phase 5, 2 h, no dependencies); 63 tickets, 140.5 h; critical path unchanged.
- Run note: `summary` is required next to `progress`. `parse_run_note` collapses it to one cleaned line; none gets "The run note has no summary: add one of at most 80 words", over 80 gets "The run note's summary has 81 words, over the 80-word limit; shorten it". Both go back through `send_back` as a retry, never a block. The implementer prompt asks for both fields. The summary is stored on the run (`runs.progress_summary`, schema version 12).
- Writer: `write_notes` checks the ticket id, writes `docs/progress/T<NN>.md` (`# T<NN> · title (date)` and the full note), then the summary as the newest `PROGRESS.md` entry; a sixth entry deletes the oldest. The archive constant stays only so agents still may not edit an old archive; it is never read or written. `docs/progress/` is a notes path.
- Check: `notes_problems` now checks `PROGRESS.md` first: at most five entries (naming the oldest), at most 80 words each, each heading naming a ticket with a `docs/progress/T<NN>.md`; no markers means no entries; broken markers are reported; the archive is ignored.
- Template: `PROGRESS.md` text, `docs/progress/.gitkeep`, a `CLAUDE.md` rule, the contract description. `spool templates check fastapi-react` passes with no `notes:` line.
- T46's flat conversion is untouched; `test_a_flat_project_is_converted_on_its_first_merge` passes unchanged.
- Decisions 510–513 (513 closes the T63 mismatch, superseding 509).
