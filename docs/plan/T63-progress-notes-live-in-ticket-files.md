### T63 · Progress notes live in ticket files; PROGRESS.md gets short entries

Each ticket's full progress note moves into its own plan file, `PROGRESS.md` keeps five short entries that link there, and the never-read archive goes away. *Depends on: — · 2 h*

- Every entry in `PROGRESS.md` and `docs/progress-archive.md` that belongs to a ticket moves verbatim into that ticket's plan file under `## Progress`, in its original order; entries that belong to no ticket move verbatim into `docs/plan/unticketed.md`, oldest first.
- A throwaway script outside the repository proves every entry at the parent commit appears byte for byte in exactly one destination file.
- `PROGRESS.md` keeps its summary (at most ten lines) and the five most recent entries, each rewritten to at most 80 words with a link to its ticket's plan file; `docs/progress-archive.md` is deleted.
- `scripts/check_decisions.py` drops everything about `PROGRESS.md`; `scripts/check_plan.py` fails, naming the entry, on a surviving archive, a sixth entry, an entry over 80 words, and an entry whose ticket has no plan file or no `## Progress` section (an entry linking `docs/plan/unticketed.md` passes those two).
- `CLAUDE.md` and `docs/plan/README.md` describe the new layout; decision entries record it, including the deliberate mismatch with generated projects, whose notes layout (T45, T46) is unchanged.

Done when:

- [ ] Every ticket's full progress note lives in its own plan file under `## Progress`, verbatim
- [ ] Entries belonging to no ticket live in `docs/plan/unticketed.md`, verbatim
- [ ] `docs/progress-archive.md` is gone
- [ ] `PROGRESS.md` keeps a summary of at most ten lines plus the five most recent entries, each at most 80 words with a link to its ticket's plan file
- [ ] `check_plan.py` fails on a surviving archive, a sixth entry, an over-long entry, and an entry whose ticket has no `## Progress` section or no plan file
- [ ] `check_decisions.py` no longer knows about `PROGRESS.md`
- [ ] `CLAUDE.md` and `docs/plan/README.md` describe the new layout, the 80-word cap, and deleting rather than archiving the oldest entry
- [ ] The template, `services/notes/write.py` and the old-project conversion are unchanged
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

## T63 · Progress notes live in ticket files; PROGRESS.md gets short entries

- CI first: main's T57 runs (Lint, Daemon tests, Frontend tests, Package, Rust) were green; nothing to fix.
- Plan: T63 added (Phase 5, 2 h, no dependencies); 62 tickets, 138.5 h; critical path unchanged.
- Move: the 80 entries of `PROGRESS.md` (5) and `docs/progress-archive.md` (75) went verbatim to the end of their tickets' plan files under `## Progress` (59 files; T26 and T53 have none yet), in their original order, archive first. Follow-up entries go to the ticket they name (T01, T28, T36, T43, T48). Sixteen entries naming no ticket file went to `docs/plan/unticketed.md`, oldest first: Restructure (before T04), Fixes, Chores, Chore · M1 findings, T29 (it has no row or plan file), Chore · Cut tokens per ticket, Chore · Real Codex check, Chore · Codex worktree guard and known limits, Chore · Docs split, Chore · Context pack reads split decisions, Chore · Dev fake runner, Faster CI, Windows git config race, Copier failure test flake, Model per role, App launch test. None had a date except T29's heading, so none was added. A throwaway script outside the repo found all 80 entries of the parent commit byte for byte, exactly once each, in `docs/plan/`.
- `PROGRESS.md`: 85 lines and a longest entry of 318 words before; the summary cut to ten lines and five entries (T60, T61, T62, T57, T63) of at most 80 words, each linking its plan file, still newest at the bottom (the context pack reads the last entries as the newest). T56's entry was deleted, its note being in its file. `docs/progress-archive.md` deleted.
- Lint: `scripts/check_plan.py` fails, naming the entry, on a surviving archive, more than 5 entries (naming the oldest), an entry over 80 words (both counts), and an entry whose `T<NN>` ticket has no plan file, no `## Progress` line or no link from the entry; an entry whose heading names no ticket must link `docs/plan/unticketed.md`. `check_decisions.py` lost its `PROGRESS.md` rule.
- Not changed: the template's `PROGRESS.md`, `services/notes/write.py`, the old-project conversion (decision 509).
- Tests: in `tests/test_layout.py`, each failure, exactly 80 words, an unticketed entry, a ticket entry that mentions `unticketed.md`, and the real repository; the `check_decisions` entry-count tests removed.
- Docs: `CLAUDE.md`, `docs/plan/README.md`; DECISIONS 507–509.
