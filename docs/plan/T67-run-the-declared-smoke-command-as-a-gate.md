### T67 · Run the declared smoke command as a gate

A gate that runs the project's own smoke command, because stack knowledge belongs in the template contract and SpoolHQ only runs commands and reads exit codes. *Depends on: T16 · 3 h*

- The template contract gains three optional commands beside `install`,
  `lint` and `test`: `format`, `smoke` and `start`. T16's contract check covers
  each one when a template declares it, on a freshly generated project:
  `format` and `smoke` must pass; `start` must launch and keep running until
  stopped.
- `start` is an argument list that starts the project's app in a non-reload
  mode suitable for a check. T70's acceptance runner uses it. It is not `dev`,
  which is reload-mode and long-running.
- A new `smoke` gate slot runs the project's declared smoke command after
  `test` and before `test_guard`, with a timeout from `gates.smoke.timeout_s`
  in `project.yaml` (default 300). Its output is trimmed per T58's budgets and
  T59's per-gate floor.
- The Gates panel shows it as its own row, "Smoke".
- A project that declares no smoke command records the gate as
  **not_checked**, with that wording, in the run record and the Gates panel.
  not_checked is never a pass and is visibly distinct from passed and from
  skipped. Silently passing is how run 2 shipped an app that does not load.
- SpoolHQ holds no stack knowledge: no browser, no HTTP client, no OpenAPI
  reading, no frontend detection. It runs a command and reads its exit code.

Done when:

- [ ] A template that declares `format`, `smoke` or `start` is contract-checked
      on each one it declares; one that declares none still passes the contract
      check
- [ ] A project whose smoke command exits non-zero fails the `smoke` gate, and
      the trimmed output names the first error
- [ ] A smoke command that outlives `gates.smoke.timeout_s` is stopped and the
      gate fails with the timeout named
- [ ] A project with no smoke command records **not_checked** in the run record
      and the Gates panel, shown differently from passed and from skipped
- [ ] The gate runs after `test` and before `test_guard`
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
