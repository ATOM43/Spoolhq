### T102 · The UI spec format: parse, validate, select

One written format for a plan's UI spec, so each UI ticket can be given the shared rules and its own screen, and nothing else. *Depends on: T101 · 2.5 h*

- A parser and validator for the UI spec: the shared sections (the Shell among them) and one section per screen.
- Selecting a screen for a ticket.
- Each screen has a status and a reference line that ties it to an image.

Done when:

- [x] Selecting a screen returns the shared sections plus that screen only
- [x] Duplicate screens, a missing Shell and oversized sections are named errors
- [x] Each screen has a status (`existing`, `changed` or `new`) and a reference line
- [x] A missing reference file is an error; unused images and screens without one are listed
- [x] Lint and tests pass, and CI is green on Linux

## Progress

- `services/uispec/` (new): `parse_ui_spec`, `check_references`, `select` and `shared_text`. Pure text in, text out; an import-linter contract keeps it free of other services.
- The format, the limits and the 31 problem codes are in [ui-spec.md](../ui-spec.md). `test_docs.py` keeps the page, the codes and the example in step; `just lint-daemon` runs it too, since a docs-only push runs only lint.
- Settled where the ticket was silent: up to three spaces may stand before a heading or a fence, as in Markdown; a Windows line ending counts as one character; `No UI` counts toward the shared limit; `reference: none` needs no mark; two screens with `route: none` don't share a route; a file that differs only in case is not reported as unused as well.
- After a fence that is never closed the rest is read as text, so later sections are still checked.
- `select` adds a line ending when the file's last section has none and another one follows it.
- Decisions 756 to 758.
