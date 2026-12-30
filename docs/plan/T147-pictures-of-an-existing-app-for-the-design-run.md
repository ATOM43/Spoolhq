### T147 · Pictures of an existing app for the design run

A feature for an existing app starts from how it looks. *Depends on: T141, T148 · 3 h*

- With confirmed commands, SpoolHQ starts the app in the sandbox, opens each route and takes a picture. The design run gets the pictures of the screens the feature touches. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- Without a start command or a browser, it works from the code as today.
- The project's own smoke command opens the pages and takes the pictures. SpoolHQ still knows no browser.

Done when:

- [ ] An app with a start command gives one picture per route
- [ ] A page that fails is named
- [ ] Nothing outside the sandbox is written
- [ ] `just lint` and `just test` pass locally, and the work is pushed
