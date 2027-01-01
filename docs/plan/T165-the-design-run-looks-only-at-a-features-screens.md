### T165 · The design run looks only at a feature's screens

A small feature shouldn't pay for a UI spec of the whole app. *Depends on: T142 · 3.5 h*

- For a feature the design run gets the brief, `CONTEXT.md` and the present UI spec. Its answer holds only the screens, shared rules and shell parts that it adds or changes.
- Code puts them into the present spec and keeps every other screen byte for byte.
- A feature without a screen skips the run's answer with a reason.
- A project without a UI spec gets the full run as today.
- Discarding a feature puts the UI spec back as it was before that feature's design run, unless the user edited it since; then it stays, and the answer says so.

Done when:

- [ ] An unchanged screen is byte for byte the same
- [ ] A changed screen says what changes
- [ ] After discarding, the UI spec is byte for byte what it was before
- [ ] A small feature costs clearly fewer tokens than a full run, measured once
- [ ] `just lint` and `just test` pass locally, and the work is pushed
