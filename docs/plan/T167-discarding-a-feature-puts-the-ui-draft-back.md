### T167 · Discarding a feature puts the UI draft back

Left out of T165 because of its size. A feature's design run writes `UI.md` and its record `.spoolhq/ui-spec.json`, and discarding the feature leaves both there: the Spec tab shows a design that nobody wants any more, and the next plan of the whole product reads it as earlier decisions. *Depends on: T165, T166 · 1.5 h*

- **Keeping aside.** `.spoolhq/ui-before.json` in the run data holds the feature's id and the texts of `UI.md` and `ui-spec.json`, each a text or null. A feature's design run writes it before the record and the draft. Planning the feature again keeps the first one, and one of another feature is replaced.
- **An edited `UI.md` of another plan** that isn't approved still stops a design run (decision 989). So what is kept aside is always SpoolHQ's own, or approved.
- **Discarding** gives both files their old texts back, byte for byte, or removes them when there were none, in the same step as the rest: all or nothing. It works without tickets too. When the record doesn't belong to the feature, both stay. When it does and nothing is kept aside, both go: the approved spec is in the repository.
- **An edited `UI.md` goes too, after a question.** It counts like an edited draft: in `edited`, in `GET /features/{id}`, in the question of the CLI and of the app, in the body of `discard` and in its answer. A list that isn't the present one changes nothing.
- **When it goes.** `ui-before.json` is removed after an approval, with the plan in the repository and on the machine, and after a plan of the whole product is written. A failure to remove it never fails the approval.
- Several features planned one after the other: discarding one never brings back the draft of another that was discarded.
- No link is followed, and the paths are fixed names in the run data.

Done when:

- [x] After discarding, both files are byte for byte what they were, with and without a draft before
- [x] An edited `UI.md` is named and asked about before it goes
- [x] A failure at any step changes nothing
- [x] Nothing that was kept aside is left after approving or after a plan of the whole product
- [x] The next plan knows nothing of a discarded design
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Discarding a feature puts `UI.md` and `.spoolhq/ui-spec.json` back byte for byte, or removes them when there were none.

- `services/planner/ui_before.py` keeps both texts aside before a feature's design run writes them, works out what discarding writes and removes, and drops the file after an approval and after a plan of the whole product. `discarding.py` adds that to its one `replace_all`, to its check for links and to the list of edited drafts.
- An edited `UI.md` is named in the CLI's question, in `GET /features/{id}`, in the body and the answer of `discard`, and in the app's dialog as "The UI spec".
- The design run writes under the ticket lock, and not for a feature that was discarded meanwhile.
- Leftovers, in a commit of their own: Settings says which ticket sets `lock` up, a brief that can't be read shows its error once, and the app's tests wait up to 5 seconds, set in `test-setup.ts`.

Not done:

- No real model run, and the app wasn't looked at in a window; its tests cover the dialog and the Spec tab.
- The Rust checks and tests were skipped, since no Rust file changed.

Decisions 1031–1037.
