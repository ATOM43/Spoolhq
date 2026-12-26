### T109 · The smoke check confirms the app shell on every page

Every ticket is built in a fresh session, so a page can come out without the shared header and navigation, or with its own copy, and all gates still pass: the template's smoke check opened only `/`. *Depends on: T106, T129 · 3.5 h*

- Two attributes in the page: `data-shell` on the app shell's root element, `data-screen="<id>"` on each screen's.
- Code decides which pages are due, from the committed UI spec and the tickets.
- The smoke command gets the pages in `SPOOLHQ_UI_PAGES` and writes what it found to `SPOOLHQ_UI_REPORT`; SpoolHQ still knows no stack and no browser.
- A built-in gate `ui_shell` after `smoke` judges the report; `gates.smoke.ui_report` makes the report compulsory.
- `fastapi-react` opens the pages and writes the report; the prompts name the markers.
- Out of scope: other gates, the merge policy, the planner, the smoke command's sandbox.

Done when:

- [x] In a project from the template, a finished page without the shared app shell fails and is named
- [x] A page that isn't built yet never fails the check
- [x] A page that shows "not found" instead of its screen fails once all its tickets are done
- [x] A project whose smoke command knows nothing of this, and an existing app without markers, shows "Not checked" and isn't blocked
- [x] The implementer knows the markers, and the reviewer doesn't reject them
- [x] Projects without a UI spec behave as before
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- The contract and the untrusted report: `services/gates/ui_report.py`; the judging: `services/gates/ui_shell.py` (855, 857). `run_gates` takes `ui_pages` and returns the report with its results.
- Due pages and the prompts' markers: `services/runloop/pages.py` (856, 859), also used by `spool gates run`, `prompt show` and `spool review`.
- `gates.smoke.ui_report` and the template contract's `ui_report` (858).
- The template: `smoke-report.js` opens the pages, `smoke-pages.js` maps a screen to a path when its route has a parameter.
- Checked with the template's real smoke script in headless Chromium: pages with the markers, one outside the shell, one that isn't found, one with a parameter with and without a map entry, one that logs an error.
- Not run with a real model.
