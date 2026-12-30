### T148 · The reviewer sees the pages, and smoke fails on broken ones

A page that looks broken doesn't pass because its tests do. *Depends on: T106, T109 · 4 h*

- The smoke check takes a picture of every page that the ticket touches. The reviewer gets it beside the reference image, when there is one.
- Smoke fails on files that can't be loaded, on errors in the browser's console and on content cut off at 1440 px.
- An image that is a copy of a reference image isn't accepted as a screenshot of the app.
- The project's own smoke command opens the pages and takes the pictures. SpoolHQ still knows no browser.

Done when:

- [ ] A missing font, a cut-off table and a console error each fail smoke with the page's name
- [ ] The reviewer's prompt has the pictures with both Claude Code and Codex
- [ ] A project without a UI works as today
- [ ] `just lint` and `just test` pass locally, and the work is pushed
