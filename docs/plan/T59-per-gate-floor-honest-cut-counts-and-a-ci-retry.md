### T59 · Per-gate floor, honest cut counts, and a CI retry

The total cap never costs a short gate its excerpt, a shrunk excerpt can't be mistaken for one cut from the log, and a PyPI hiccup doesn't turn CI red. *Depends on: — · 1.5 h*

- The 1,000-character floor applies per gate: only a gate that can't keep it becomes its summary line; every gate does only when none can.
- A shrunk excerpt starts with a line saying it was shrunk to fit alongside the other failing gates, naming its log, and its new cut markers say they count excerpt lines; an unshrunk excerpt is unchanged.
- The CI step that installs `just` tries three times with a short backoff, in a plain `bash` loop on every runner.

Done when:

- [ ] A small gate keeps its real excerpt when a large gate is shrunk
- [ ] Only gates under the floor become summaries; all-under still collapses all
- [ ] A shrunk excerpt's cut markers are unmistakably distinct from T54's, and it names its log path
- [ ] An unshrunk excerpt is byte-identical to T58's output
- [ ] The `just` install retries three times before failing a CI job, on all three runners

## Progress

## T59 · Per-gate floor, honest cut counts, and a CI retry

- CI first: main's T58 runs were green (Lint, Package; Daemon tests finishing); nothing to fix.
- Plan: T59 added (Phase 5, 1.5 h, no dependencies); 58 tickets, 126.5 h; critical path unchanged. T25 and T53 untouched.
- Gates: `fit_excerpts` applies the 1,000-character floor per gate: while the share is under it, the longest gate still to cut becomes its summary and the rest share the room again; all become summaries only when none can keep 1,000. A shrunk excerpt (`_recut`) starts with `[shrunk to fit alongside N other failing gates; full log: …]` and its new markers read `[… N excerpt lines cut to fit, not log lines …]` (`build_excerpt`'s new `cut`); unshrunk excerpts are unchanged. The log is still not read at prompt time.
- Measured as in T58 (four full gates, this repo's notes, 120,000 budget): 17,642 characters of gate output (T58: 18,750), still only `DECISIONS.md` trimmed.
- CI: the `just` install in all six workflows is a three-try `bash` loop (10 s, 20 s); checked locally under `bash -eo pipefail` for a pass on the third try and a fail after three.
- Tests: a 400-character gate stays whole beside a shrunk one, only the gate under the floor becomes a summary, all under the floor gives exactly the summaries, shrunk wording and log line, unshrunk markers unchanged, four full gates within the total.
- Docs: `gates.md`, `context.md`, `architecture.md` (CI); DECISIONS 490–492.
