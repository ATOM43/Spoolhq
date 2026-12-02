### T68 · Render smoke gate

A gate that loads the built frontend against the running backend and fails if the page is empty. *Depends on: T67 · 2.5 h*

- Extends the `smoke` gate with a browser phase, run after the API phase and
  only if it passed: build the frontend with its declared command, serve it,
  point a headless browser at the entry route with the API running against the
  imported sample data.
- Three assertions, all deterministic: the page's main region contains
  rendered text beyond the static shell; no uncaught exception and no
  `console.error`; every network request the page makes returns < 400.
- `gates.smoke.routes` lists additional routes to load (default: the entry
  route only). `gates.smoke.browser` can turn the phase off for a project with
  no frontend.
- Playwright, pinned exactly, installed by the template's `install` command,
  with its browser download cached per machine rather than per worktree.
- The failure message carries the first console error and a screenshot path
  under the attempt's run directory.
- A browser that cannot be launched records the phase as `skipped` with the
  launch error. It must not pass.

Done when:

- [ ] On the dogfood `sim-dashboard` repo as merged, the gate fails: the page
      renders its shell and no data
- [ ] A project whose frontend renders real data from the sample import passes
- [ ] A deliberately thrown `console.error` in a fixture app fails the gate and
      the message quotes it
- [ ] The screenshot is written under `runs/<ticket>/<attempt>/`
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
