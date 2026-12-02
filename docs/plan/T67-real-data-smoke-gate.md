### T67 · Real-data smoke gate

A gate that imports the project's own sample data and asks the API whether the answers come back. *Depends on: nothing · 2.5 h*

- A new built-in gate, `smoke`, running after `test` and before `test_guard`.
  Configured by `gates.smoke` in `project.yaml`: `enabled` (default true when
  the repo has a sample-data directory), `data_dir` (default: the directory the
  template declares as its inputs), `timeout_s` (default 180).
- The gate starts the project's API through its declared command, runs the
  project's documented import against `data_dir`, then calls every `GET`
  operation in the OpenAPI schema. For an operation whose parameters are all
  resolvable from data already returned by an earlier call, it sweeps **every**
  combination it can construct, not one sample.
- Any 4xx or 5xx fails the gate. The failure names the method, path, resolved
  parameters, status and the response `detail`, trimmed per T58's budgets.
- The gate runs outside the agent's sandbox, as the other gates do, so it does
  not depend on D6.
- A project with no sample data directory skips the gate and records
  `skipped`, with the reason, rather than passing silently.
- The Gates panel shows it as its own row, "Smoke".

Done when:

- [ ] On the dogfood `sim-dashboard` repo as merged, the gate fails and names
      `GET /api/revisions/compare` with `from_revision_id` = rev1, status 400,
      detail about mismatched sample frequencies
- [ ] Replaying the dogfood run's T05 attempt through the gate set rejects it
- [ ] A project whose sample import raises before migrations fails the gate
      rather than printing raw SQL errors and passing
- [ ] A repo with no sample data records the gate as skipped with its reason
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
