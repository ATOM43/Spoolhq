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
