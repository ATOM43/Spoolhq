### T26 · Documentation and release

What a stranger needs to install it and trust it. *Depends on: T50, T52, T53, T74, T118, T119, T120, T144, T146, T147, T149, T154, T155, T158, T161 · 2.5 h*

- README: what it is, install, a first project in five minutes, screenshots.
- `docs/`: architecture, ticket format, writing a template, writing a tracker adapter, security model.
- `DECISIONS.md`: stack choices, files plus SQLite for storage, why no skip-permissions, alternatives considered (Kontora as a base, Electron, cookiecutter).
- Tag v0.1.0 with installers attached.

Done when:

- [ ] Someone else installs it and runs a template project from the README alone
- [ ] Every v1 item in the overview maps to a ticket, a test or a doc page
- [ ] `just ci-others` passes on the commit that gets the release tag, and the tag's own runs are green on all three systems before the draft release is published
