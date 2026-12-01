### T54 · Gate feedback the implementer can act on

A retry sees every error it has to fix, the block reason names every failing gate, and each attempt keeps the prompt it was sent. *Depends on: — · 3 h*

- `build_excerpt` keeps a log within 25% of its 8,000-character budget whole; each gate gets its own budget.
- When it has to cut: every diagnostic whole first (ruff's `-->` location and source context count as part of it), then the head, then the tail; only other lines are cut, marked `[… N lines cut …]`.
- `_priority` recognises ruff, mypy, eslint, tsc and pytest diagnostics by their structure.
- Diagnostics that don't fit are counted in a last line with the full log's path; every excerpt ends with that path, relative to the workspace.
- The block reason lists every failing gate in run order: `gates failed after 3 retries: just lint, test guard`.
- The rendered prompt is written to the attempt's `prompt.md`, with its SHA-256 on the attempt row.

Done when:

- [ ] Plan.md lists T54, T55, T56 and T57, with consistent table, totals, critical path and roadmap
- [ ] T25 and T53 are unchanged in Plan.md
- [ ] A log within 25% of the budget is never cut
- [ ] A cut excerpt contains every diagnostic that fits, whole, before any head or tail filler
- [ ] `_priority` recognises ruff, mypy, eslint, tsc and pytest diagnostics
- [ ] An over-budget excerpt names how many errors were dropped and where the full log is
- [ ] The block reason names every failing gate, in run order
- [ ] Each attempt stores its rendered prompt and a matching SHA-256
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

## T54 · Gate feedback the implementer can act on

- Plan (with the ticket): T54–T57 added (Phase 5, no dependencies; 56 tickets, 124 h); critical path unchanged (48.5 h); T25 and T53 untouched.
- CI first: main's latest runs (T25) were green; nothing to fix.
- Gates: `build_excerpt` keeps output within 25% of the 8,000-character budget whole; over that, whole diagnostics first (`diagnostic_blocks`), then head, tail and the window before the first failure, never splitting a dropped one; `_priority` knows ruff, mypy, eslint, tsc and pytest shapes; every excerpt from a log ends with its path relative to the workspace, or the count of diagnostics left out (`run_gates(…, log_root=)`).
- On the dogfood logs: 9,308 chars, 4 → 15 of 15 diagnostics; 8,023 chars, 4 → 13 of 13.
- Run loop: the block reason lists every failing gate in run order (`GateRun.failed_commands`, also for gates on merged code); each attempt writes `prompt.md` before the agent runs, with its SHA-256 in `attempts.prompt_sha256` (schema 11, `services/runs/prompts.py`).
- Context: the render-side cap (`GATE_EXCERPT_MAX`) is 10,500 so the slack survives rendering (asked of the user).
- Tests: the two dogfood logs as fixtures, a 120,000-character log with 400 diagnostics, each diagnostic shape, the recipe-only log, eslint file lines, filler never splitting a diagnostic, two failing gates in the reason, `prompt.md` and its hash per attempt, and the round trip from `gates.json` into the retry prompt.
- Docs: `gates.md` (the excerpt), `run-loop.md`, `runs.md`, `context.md`; DECISIONS 479–482.
