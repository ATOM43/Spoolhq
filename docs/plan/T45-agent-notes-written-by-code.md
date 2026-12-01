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
