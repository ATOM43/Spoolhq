### T102 · The UI spec format: parse, validate, select

One written format for a plan's UI spec, so each UI ticket can be given the shared rules and its own screen, and nothing else. *Depends on: T101 · 2.5 h*

- A parser and validator for the UI spec: the shared sections (the Shell among them) and one section per screen.
- Selecting a screen for a ticket.
- Each screen has a status and a reference line that ties it to an image.

Done when:

- [ ] Selecting a screen returns the shared sections plus that screen only
- [ ] Duplicate screens, a missing Shell and oversized sections are named errors
- [ ] Each screen has a status (`existing`, `changed` or `new`) and a reference line
- [ ] A missing reference file is an error; unused images and screens without one are listed
- [ ] Lint and tests pass, and CI is green on Linux
