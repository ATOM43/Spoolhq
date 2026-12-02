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
- A project that declares no smoke command records the gate as
  **not_checked**, with that wording, in the run record. not_checked is never
  a pass and is distinct from passed and from skipped. Silently passing is how run 2 shipped an app that does not load.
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
- [ ] A project with no smoke command records **not_checked** in the run record,
      distinct from passed and from skipped
- [ ] The gate runs after `test` and before `test_guard`
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

`project.yaml`'s `commands` and the template contract (`spoolhq-template.yaml`) gain optional `format`, `smoke` and `start` commands, under the same no-shell rule as the gates. A `smoke` gate runs `commands.smoke` right after `test` and records one of four statuses in `gates.json`: passed; failed (a timeout fails too, with the message naming the `gates.smoke.timeout_s` limit, default 300 s); skipped (`gates.smoke.enabled: false`); or the new `not_checked` (no smoke command declared). `not_checked` doesn't fail the run (it is in `GATE_OK`) but is never reported as a pass: `spool gates run` prints "not checked (no command declared)". The Run tab has no `not_checked` row yet and shows it as skipped, marked as a shortcut for T39.

The template contract check (`spool templates check`) runs a declared `smoke` as its gate, requires `format` to exit 0, and requires `start` to keep running for 5 s (`START_HOLD_S`, through the new `seconds_alive` in `services/gates/process.py`), then stops its process group. `Commands.allowed()` leaves out `start`, since it never exits. New tests: `tests/services/gates/test_smoke.py` and `tests/services/runloop/test_smoke_gate.py`, plus additions to the contract-check, CLI, workspace and artifacts tests. Docs: `gates.md`, `project-yaml.md`, `templates.md`.

Follow-up (`7fb2a80`): the contract check ran `start` without a port, so fastapi-react's `just start` bound 8000 and was reported as "exited after 0.0s" whenever something else held that port. `check_start` now appends a free ephemeral port and reports a port taken in between as such (DECISIONS 516).
