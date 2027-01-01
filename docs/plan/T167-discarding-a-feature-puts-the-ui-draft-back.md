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

- [ ] After discarding, both files are byte for byte what they were, with and without a draft before
- [ ] An edited `UI.md` is named and asked about before it goes
- [ ] A failure at any step changes nothing
- [ ] Nothing that was kept aside is left after approving or after a plan of the whole product
- [ ] The next plan knows nothing of a discarded design
- [ ] `just lint` and `just test` pass locally, and the work is pushed
