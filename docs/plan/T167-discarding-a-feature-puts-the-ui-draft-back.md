### T167 · Discarding a feature puts the UI draft back

Left out of T165 because of its size. A feature's design run writes `UI.md`, and discarding the feature leaves it there. *Depends on: T165, T166 · 1.5 h*

- **Before the first write** for a feature, `UI.md` and `ui-spec.json` are kept aside as they are. Changes of the user in the draft of another plan then no longer stop planning.
- **Discarding** puts both back byte for byte, in the same step as the rest. Was there none before, both go. When the user edited `UI.md` since, it stays, and the answer of the CLI and of the route says so.
- **Approving**, and a plan of the whole product, remove what was kept aside.
- Several features planned one after the other: discarding one must not bring back the draft of another that was discarded or approved before.

Done when:

- [ ] After discarding, both files are byte for byte what they were, with and without a draft before
- [ ] An edited `UI.md` stays, and the CLI and the route say so
- [ ] A failure at any step changes nothing
- [ ] Nothing that was kept aside is left after approving or after a plan of the whole product
- [ ] `just lint` and `just test` pass locally, and the work is pushed
