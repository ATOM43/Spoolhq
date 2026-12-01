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
