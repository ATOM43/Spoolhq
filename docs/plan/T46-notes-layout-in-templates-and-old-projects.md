### T46 · Notes layout in templates and old projects

Start new projects with the split notes layout, convert old flat ones, and hold file size in every project. *Depends on: T45 · 2 h*

- Template (fastapi-react): `PROGRESS.md` with a short summary heading and the empty `spoolhq:recent` markers; `DECISIONS.md` with the index header and no entries, plus `docs/decisions/.gitkeep`; a rules-only `CLAUDE.md` saying progress and decisions go in the run note, never into the notes files; `notes.decision_areas` with the default list in the generated `project.yaml`. The template's contract check also runs the notes check, so a freshly generated project passes it before any ticket runs.
- File size as a built-in gate: `gates.max_file_lines` in `project.yaml` (default 500, 0 turns it off) checks only text files the ticket added or changed, counted like SpoolHQ's own script. A changed file must stay within the limit, unless it was already over before the ticket and didn't grow. Lockfiles, minified files and `gates.max_file_lines_exempt` (globs, default `["**/*.lock", "**/*-lock.*", "**/*.min.*"]`) are exempt. It runs after lint and test and fails with "<path>: 612 lines, over the 500-line limit" or "<path> grew from 640 to 655 lines; it was already over the limit", back to the implementer like any gate failure. The Gates panel shows it as its own row, "File size". A template's own line check stays.
- Old flat projects are converted on their first merge, before the new notes are written, in the same commit: PROGRESS without markers keeps everything and gets the markers at the end; a flat `DECISIONS.md` has every entry moved word for word into `docs/decisions/general.md` in the T45 format, keeping its number (unnumbered entries numbered in order of appearance), and becomes the index. The notes check runs afterwards; a file that can't be parsed into entries blocks the ticket with "DECISIONS.md couldn't be converted: <reason>" and changes nothing. The commit body records the conversion.
- SpoolHQ's own `scripts/check_decisions.py` also fails when `PROGRESS.md` holds more than 5 recent entries: "PROGRESS.md has 7 recent entries; move the oldest to docs/progress-archive.md".

Done when:

- [ ] Plan.md lists the extended T46 and T47, with consistent table, totals and critical path
- [ ] A project generated from the template passes the notes check before any ticket runs
- [ ] A flat project is converted on its first merge with every entry kept word for word
- [ ] A ticket that makes a file too long fails its gates in every project, including existing repos
- [ ] SpoolHQ's own lint fails when PROGRESS has more than 5 recent entries
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
