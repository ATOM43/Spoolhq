### T112 · A repo's own notes files are never rewritten

SpoolHQ keeps its notes in `docs/spoolhq/` in a repo that has notes files of its own, and never edits, moves or splits a file it didn't create. *Depends on: T64, T88 · 3.5 h*

- `notes_home` in `services/notes/` picks one of two homes, root or `docs/spoolhq/`, from the files in a commit or folder. All notes files move together; there is no setting.
- The merge decides from main's commit, the guard and the prompts from the worktree's base commit.
- The writes, the notes check, the diff guard, the context pack, the reviewer and the planner take their paths from the home. `docs/spoolhq/` is always off limits to agents; the repo's own notes files are ordinary files.
- The prompt shows the repo's own `DECISIONS.md` in its own block and only names its `PROGRESS.md`. Prompts for root-home projects don't change.
- The flat-notes conversion is deleted.
- `POST /api/repos/inspect` gains `notes_dir`; the New project dialog and `spool init` say where the notes go.
- A symlink at or below `docs/spoolhq` is refused.
- Out of scope: T74's reserved-name check.

Done when:

- [x] A repo with its own `PROGRESS.md`, `DECISIONS.md` or `docs/decisions/` merges tickets, and those files keep their exact bytes
- [x] SpoolHQ's notes for that repo live only in `docs/spoolhq/`
- [x] Template projects and repos without notes files work as before, with unchanged prompts
- [x] The conversion code is gone
- [x] Agents can't edit SpoolHQ's notes, and can edit the repo's own
- [x] A copy of sim-results-dashboard merges a ticket
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- `services/notes/home.py` holds the two homes, the choice and `is_notes_path`; `services/git/commit_files.py` reads a commit for it. A git failure is an error, never "no notes files", which would have meant the root.
- `write_notes`, `notes_problems` and `is_notes_path` require the home, so no caller can forget it. `RunContext.notes_home` gives the base commit's.
- Beyond the four names in the ticket: a name in another case counts as existing, a symlinked notes file is the repo's own, and the reviewer (evidence and scope) and the planner's item check follow the home too.
- A template whose `DECISIONS.md` has index lines but whose `PROGRESS.md` has no markers is now taken as having its own notes, so the template check no longer judges it.
- Tests: the home table on a commit and on a folder; merges with a prose `DECISIONS.md`, a CRLF `PROGRESS.md` with a bad byte and a `docs/decisions/0001-…`, each with an unchanged blob id; seven merges in a row; a pull request; the guard in both homes; links. With `notes_home` always returning root, 19 of them fail. A fake-agent ticket merged into a copy of sim-results-dashboard, whose `DECISIONS.md` kept its blob id. No real agent ran and the app wasn't opened.
- Decisions 726–728.
