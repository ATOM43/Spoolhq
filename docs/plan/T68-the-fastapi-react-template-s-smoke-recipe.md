### T68 · The fastapi-react template's smoke recipe

The first template to declare a smoke command, proving the app loads real data, not only that its code passes tests. *Depends on: T67 · 3 h*

- `just smoke` in the fastapi-react template: start the backend with `just
  start <port>` on a free port and a fresh database, seed one item through the
  app's own API (`POST /api/items`), read it back from its read endpoint, build
  and serve the frontend, load the entry route in a headless browser, and fail
  on a missing item, an empty render, an uncaught exception or a console
  error.
- The template declares `just smoke` as its `smoke` command under T67's
  contract.
- Playwright is pinned exactly in the template's own dev dependencies, never in
  SpoolHQ, and installed by the template's `install` command.
- The command is self-contained: it starts what it needs, tears it down on
  success, failure and interruption, and leaves no process running. A leaked
  server would wedge every later attempt.
- On failure it exits non-zero with the first error and writes a screenshot
  to `.smoke/failure.png` in the worktree. Everything it writes goes to
  `.smoke/`, which the template git-ignores. SpoolHQ decides whether to run the
  gate at all from `gates.smoke` config.

Done when:

- [ ] On the dogfood `sim-dashboard` repo as merged, `just smoke` fails: the page
      renders its shell and no data
- [ ] A project whose frontend renders the item seeded through its API passes
- [ ] A deliberately thrown `console.error` in a fixture app fails the command
      and the message quotes it
- [ ] After a passing run, a failing run and a timed-out run, no server or
      browser process started by `just smoke` is still running and its ports are
      free
- [ ] The screenshot is written to the git-ignored `.smoke/` in the worktree
- [ ] Playwright appears only in the template's dev dependencies, pinned to an
      exact version
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

The fastapi-react template declares `smoke: just smoke` and `start: just start` in its contract. `just start port=8000` applies the migrations and runs uvicorn on 127.0.0.1 without reload until stopped. `just smoke` runs `frontend/scripts/smoke.js`, which starts the API through `just start` on a free port with a fresh database, seeds an item through `POST /api/items` and reads it back, builds and serves the frontend, and loads it in headless Chromium. It fails with the step, the URL and the first browser error (a missing item, an uncaught exception or a `console.error`), writes a screenshot to the git-ignored `.smoke/`, and stops everything it started. Playwright 1.65.2 is a pinned dev dependency of the template's frontend, and `just install` fetches the Chromium shell.

Project creation now copies `format`, `smoke` and `start` from the template's contract into `project.yaml` (`OPTIONAL_COMMANDS` in `services/creation/job.py`); the checked gates still come from the request. `tests/templates/test_fastapi_react_smoke.py` (marker `template_smoke`) runs the real recipe on one generated project: the contract check passes, a fresh project passes, and a 500 from a read endpoint, an empty render (with a screenshot), a component that throws on mount, a `console.error` and a backend that never answers each fail as named, with nothing left running after the gate's timeout. A new `Template smoke` workflow runs these on Linux, macOS and Windows. Docs: `templates.md`, `gates.md`.
