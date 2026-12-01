### T45 · Agent notes written by code

Make SpoolHQ the only writer of a project's notes files. *Depends on: T14, T16 · 1.5 h*

- The implementer returns, in its final message as today, a structured run note: `progress` (one entry, 1 to 1,500 characters) and `decisions` (0 to 5, each with `area`, `title` of one line up to 100 characters, and `text` up to 2,000 characters). SpoolHQ cleans every field first: control characters removed, no newline or ` · ` in a title, a text line starting with `#` indented by one space. The prompt says to put progress and decisions only in the note and never to edit the notes files, overriding the repo's own `CLAUDE.md`. A missing or unreadable note fails the attempt with "The agent didn't return its run note", retried like a gate failure.
- Areas come from `notes.decision_areas` in `project.yaml`, default `[general, api, data, ui, infra, testing]`; an unknown area fails the attempt with "Unknown decision area '<x>'; use one of: …", counted against the gate retries.
- A diff (against the merge base) that adds or changes `PROGRESS.md`, `DECISIONS.md`, `docs/progress-archive.md` or anything under `docs/decisions/` fails the policy step with "The agent edited notes files: <file>; put progress and decisions in the run note instead" and goes back to the agent as a retry.
- At merge, in the same commit and under the run lock, SpoolHQ writes the notes, byte-exact outside what it adds: the entry `### T07 · <title> (<date>)` at the top of `PROGRESS.md`'s managed part between `<!-- spoolhq:recent:start -->` and `<!-- spoolhq:recent:end -->` (markers added at the end on the first merge), the newest 5 kept there and older ones moved word for word to the end of `docs/progress-archive.md`; each decision as `NNN. <title>` with its text indented in `docs/decisions/<area>.md` plus `NNN · <title> · docs/decisions/<area>.md` in the `DECISIONS.md` index (split layout), or appended to a flat `DECISIONS.md` in the same format.
- A notes check before the integration commit (a service, for T46 too): every index line matches exactly one entry and the reverse, numbers have no gaps or duplicates, titles match; a failure blocks the ticket with "The notes files don't match: <first problem>".
- The dev fake runner returns a structured note in every implementer scenario.

Done when:

- [ ] Plan.md lists T45 and T46, with consistent table, totals and critical path
- [ ] After many merges, PROGRESS holds the newest 5 entries and nothing is lost
- [ ] Each decision lands in its area file with an index line, written by code
- [ ] An agent diff touching the notes files goes back to the agent as a retry
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

## T45 · Agent notes written by code

- Plan: T45 split into T45 (this, 1.5 h) and T46 · Notes layout in templates and old projects (Phase 3, 1.5 h, depends on T45); T23 also depends on T46; 45 tickets, 102 h; critical path unchanged (44 h).
- Run note: the implementer ends its final message with a `<run-note>` JSON block (`progress`, 1–1,500 characters; 0–5 `decisions` with `area`, `title` ≤ 100, `text` ≤ 2,000), read and cleaned by `services/notes/note.py` (control characters, one-line titles without ` · `, `#`/`<!--` lines indented, blank lines out of decision text). Missing or unreadable → "The agent didn't return its run note"; unknown area → "Unknown decision area '<x>'; use one of: …"; both a gate retry (`send_back`, `gates.json` `{"stopped", "refused"}`) with the message in the next prompt. Stored on the run (`progress_note` + new `decisions`, schema 8, `record_run_note`). `notes.decision_areas` in `project.yaml` (default `general, api, data, ui, infra, testing`), listed in the prompt, which now forbids editing the notes files over the repo's `CLAUDE.md`. `RESULT_LIMIT` 4,000 → 16,000 so the longest note survives Codex's summary.
- Guard (`services/runloop/guards.py`, split out of `machine.py` with the settings checks): an attempt's branch adding, changing, deleting or renaming `PROGRESS.md`, `DECISIONS.md`, `docs/progress-archive.md` or `docs/decisions/**` fails the `policy` step with "The agent edited notes files: <file>; put progress and decisions in the run note instead" and retries; the diff starts at the newest commit no attempt made (PR squash, merge of main) or the base.
- Merge (`services/notes/write.py`, `check.py`): `PROGRESS.md` entries `### T07 · <title> (<date>)` at the top between the `spoolhq:recent` markers (added at the end when missing), newest 5 kept, older moved word for word to `docs/progress-archive.md`; decisions as `NNN. title` + indented text in `docs/decisions/<area>.md` with `NNN · title · path` index lines, or appended to a flat `DECISIONS.md`; bytes kept outside the additions; then `notes_problems` (index ↔ entries, gaps, duplicates, titles) blocks with "The notes files don't match: <first problem>". `services/context/progress.py` removed.
- Dev fake runner: every implementer scenario returns a note with one `general` decision; `review-changes`' second attempt returns two.
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=review-changes` on its own port, a fresh empty-repo project with `true` commands, one hand-added ticket): T01 merged after a review retry; `PROGRESS.md` held the managed part with `### T01 · Add a greeting (2026-11-20)`, `DECISIONS.md` the index lines 001 and 002, and `docs/decisions/general.md` both entries.
- Tests: notes (parsing, every refusal, cleaning, the seven-merge window and archive with bytes outside the markers kept, markers added, broken markers, flat layout, symlink refusal, the round trip through decision 331's reader, each check problem), runloop (two decisions in two areas through a merge, unknown area and missing note retried, each notes path refused, a broken index blocking, the guard against main moving, a PR squash, a conflict merge and a rename), run log schema 8, settings, prompt areas, dev scenarios.
- Docs: `integration.md` (Notes files), `context.md` (The run note), `run-loop.md`, `runs.md`, `project-yaml.md`, `agents.md`, `architecture.md`; DECISIONS 409–415.
