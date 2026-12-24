### T117 · The run and the CLI show who stepped in

What T116 left out to stay within its size: the Run tab and the CLI, and what you approved or rejected. *Depends on: T116 · 1.5 h*

- The Run tab says above the transcript when the resolver changed the ticket before the attempt in view, or sent that attempt a note, and opens to the text.
- `spool tickets show` prints the ticket's history, one line per entry.
- The history has a waiting ticket's approval, with why it waited, and its rejection, with the user's note.
- Display only: nothing changes in how tickets run, block or merge.

Done when:

- [x] The Run tab shows what the resolver did before the attempt in view, on that attempt only for a note
- [x] `spool tickets show` prints one line per history entry
- [x] Approving and rejecting a waiting ticket are in the history, a rejection with its exact note
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- The draft's two failing desktop tests: the new line read `resolutions` without a guard, so a run answer without that field took the whole Run tab down. The older `Resolutions` list accepts a missing one; the line now does too, and those tests are unchanged.
- An approval is read from the run going on after `awaiting_approval`, since approving a ticket held by a dirty main checkout or by the authoring pass leaves no event of its own. It has no note: approving doesn't take one. Changes requested on GitHub are neither.
- A note is shown again on the attempt that repeats an interrupted one, because its prompt has the note too.
- The app itself was not opened.
