### T73 · Coverage ratchet tolerance

Nine of dogfood run 2's 43 attempts were lost to the coverage ratchet, most over a fraction of a point, and they produced tests aimed at the number. The check gets a tolerance, measured against a mark that only rises. *Depends on: T48 · 2 h*

- **A high-water mark** per project: the highest total a merged ticket reached. It rises at a merge, never falls, and is kept with the run history, outside every worktree. A project with none is seeded by its first measured run, which doesn't fail on coverage.
- **The rule**: the check fails only below the project's absolute floor, or more than `gates.coverage_tolerance` (default 1.0 points) below the mark. The floor holds whatever the tolerance; 0 fails any drop.
- **The message** names the measured total, the mark, the tolerance, the floor and which condition failed.
- **The retry prompt** for a `coverage` failure says to test the ticket's behaviour, not the number.
- **The Gates panel and `spool`** show the numbers, and a pass within the tolerance reads as a pass with the room left.
- **A merge that raises the mark** records it on the run.
- Out of scope: patch coverage (only the changed lines), the test guard's other checks, the failure classes, the attempt cap, the no-progress rule and the reviewer.

Done when:

- [x] A per-project high-water mark exists, rises only, and is not writable from a worktree
- [x] The check fails only below the floor, or more than the tolerance below the mark
- [x] `coverage_tolerance` is per-project, defaults to 1.0, and 0 fails any drop
- [x] The T10 case, 99.4 to 98.8, now passes, asserted by name
- [x] Ten consecutive 0.9-point drops do not move the mark, and the eleventh cumulative drop still fails
- [x] A failing message names measured, mark, tolerance, floor and which condition failed
- [x] The `coverage` retry prompt carries the threshold and the line about not writing tests for the number
- [x] The Gates panel and `spool` show measured, mark and tolerance, and a pass within tolerance reads as a pass
- [x] Plan.md, the T73 file and the totals are updated
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-17.** The rule is `Coverage` in `services/gates/coverage.py`; the mark is read back from the merges' `integrate` events (decisions 640–643). No schema version.

- **Before this** the guard allowed 0.5 points below the last merge, not zero, and projects had no coverage floor. `gates.coverage_floor` is new and defaults to 0, so no project gets a stricter check it didn't ask for.
- **The mark** replaces `<workspace>/coverage.json`, which is only read, to seed a project from before. `record_merge` writes the event for local, direct, recovered and pull-request merges, and a `run.phase` line.
- **Surfaces**: a row under Test guard in the Gates tab, a transcript note when the mark moves, `spool runs show`.
- **Replay of run 2's nine coverage rejections** at their recorded totals, against its real mark of 100% (T01): four pass (T02 ×2 at 99.49%, T04 ×2 at 99.12%), five still fail (90.91, 96.5 ×2, 98.82, 98.55). The same mark would also have rejected T06 to T09, which merged at 98.84%: 0.43 points below the merge before, 1.16 below the mark.
