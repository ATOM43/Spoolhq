### T58 · Cap gate excerpts across all gates

All of an attempt's gate excerpts together stay within a total cap, and a gate failure never makes the next prompt fail to build. *Depends on: — · 1 h*

- A total cap above the per-gate one: over it, the longest excerpt is cut first until all fit, so a short gate is never lost to a long log; a cut excerpt keeps its diagnostics first, its dropped-count line and its log path.
- When even that can't fit, each gate is one summary line (diagnostic count and log path) under its command and exit code, instead of a `ContextBudgetError`.
- The prompt hash covers the redacted `prompt.md`, not the string sent; recorded as a decision.

Done when:

- [ ] Combined gate excerpts are bounded by a stated total cap
- [ ] Over the cap, the largest excerpt shrinks first and no gate disappears
- [ ] A gate failure can never raise `ContextBudgetError`; the prompt always builds
- [ ] A single under-cap gate produces byte-identical output to T54
- [ ] The prompt-hash limitation is recorded as a decision with an index line

## Progress

## T58 · Cap gate excerpts across all gates

- CI first: main's T55 daemon tests had failed on macOS only, a PyPI connection error installing `just`; rerun.
- Plan: T58 added (Phase 5, 1 h, no dependencies); 57 tickets, 125 h; critical path unchanged. T25 and T53 untouched.
- Gates: `fit_excerpts` keeps all of an attempt's gate excerpts within `EXCERPTS_TOTAL` (21,000, two gates at full size): over it each gate gets an equal share, short ones first, so only the longest are cut, rebuilt by `build_excerpt` (new `left_out_before`, `slack`) with whole diagnostics first, the summed dropped count and the log path; under 1,000 per gate each is `excerpt_summary`'s one line (diagnostic count, log). `GATE_EXCERPT_MAX` stays 10,500.
- Run loop: `previous_attempt` fits the stored excerpts and passes each gate's summary (`GateFailure.summary`).
- Context: when the untrimmable part leaves under 2,000 characters, the renderer swaps each gate's output for its summary (cut `gate output: [trimmed: summaries only, no room]`) instead of raising; only a ticket too big on its own still raises.
- Measured (this repo's notes, a 6,000-character ticket, four gates at full size, 120,000 budget): excerpts 39,630 → 18,750; before, `PROGRESS.md` and `DECISIONS.md` were left out; after, only `DECISIONS.md` was trimmed.
- Tests: one gate unchanged, the larger of two shrunk and the short one whole, a shrunk excerpt's diagnostics and last line, four full gates within the total, too many gates as summaries, summary counts; the renderer's summary fallback and a still-too-big ticket; four full gates through the run loop.
- Docs: `gates.md` (total across gates), `context.md`, `runs.md` (the prompt hash covers the redacted file); DECISIONS 487–489.
