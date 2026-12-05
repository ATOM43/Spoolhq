### T70 · Acceptance tests land before the implementer

The implementer is judged by tests it did not write and cannot change. *Depends on: T67, T69 · 4 h*

- After `plan approve`, and before the first attempt of each ticket, the
  planner's backend runs once more in an authoring pass: with the ticket, the
  spec and T69's evidence inventory, it turns that ticket's Done-when items
  into declarative black-box cases in YAML, under a directory the template
  declares (`gates.acceptance_dir`, default `tests/acceptance/`). Never tests
  in the project's own language or framework: that would make SpoolHQ know
  every stack it supports.
- A case is exactly one of two kinds. An **HTTP case**: method, path, optional
  body, expected status and expected response subset (the named fields must
  match, others are ignored). A **command case**: argument list, expected exit
  code and expected stdout match. No third kind, no expression language, no
  conditional. Values are anchored to the project's sample data, per T69.
- SpoolHQ ships the runner for those two kinds and nothing else. For HTTP
  cases the runner binds a free ephemeral port, passes it to the template's
  declared `start` command (T67) as its last argument, waits a bounded time
  for it to answer, runs the cases against the base URL derived from that
  port, and stops everything it started, on success, failure and timeout.
  It never reads a configured URL and never uses port 8000. A ticket with only
  command cases needs no `start`; command cases run in the worktree with no
  shell, and their argument lists are limited to the commands the implementer
  may run.
- The runner cleans up after itself rather than relying on the gate's
  process-group kill, which on Windows does not cover a child left after a
  normal exit: a leaked server would hold a port and make the next attempt's
  run meaningless.
- `gates.acceptance.start` is only an override, for a repo with no template,
  matching how T43 pre-fills the other stack commands. When set, it is used in
  place of the declared `start`.
- The same cases are the yardstick when the implementer's model is swapped,
  which is why they must not be language-specific.
- Those cases are committed to main by code, not by the agent, before the
  ticket's worktree is created. The commit message names the ticket.
- The context pack tells the implementer the cases exist, where they are, and
  that it must make them pass without editing them.
- The test guard is extended: ANY change to any file under
  `gates.acceptance_dir` (a changed expected status, a field dropped from an
  expected subset, a widened stdout match, a deleted case, an emptied or
  deleted file, an added file) fails the policy step with "The agent changed
  its acceptance cases: <file>" and returns as a retry.
- The cases run as their own `acceptance` gate, after `smoke`, reported
  separately from `test`, so "the ticket's own criteria fail" is
  distinguishable from "the suite regressed". Outcomes follow T67:
  `passed`, `failed`, and `not_checked` when the ticket has no cases,
  including one carrying T69's `unanchored_criteria`; never a pass.
- A ticket whose criteria cannot be expressed fails the authoring pass and
  goes to `awaiting_approval` with the reason and the item that defeated it,
  rather than running unguarded.
- The user can edit the cases before the ticket runs; the ticket drawer shows
  them, and the plan-approval step shows the count per ticket.

Done when:

- [ ] A fixture ticket's criteria become YAML cases, committed to main by
      SpoolHQ before its worktree exists
- [ ] Both case kinds pass and fail correctly, with unnamed response fields
      ignored
- [ ] The guard refuses each weakening edit: a deleted case file, an emptied
      one, an expected status changed from 200 to 400, a field removed from an
      expected subset, and a stdout match widened to always pass
- [ ] A ticket with no cases, or carrying `unanchored_criteria`, reports
      `not_checked` and never a pass
- [ ] An inexpressible criterion stops the ticket at `awaiting_approval`,
      naming the item
- [ ] The runner binds a free port, passes it to `start`, and works with
      something else holding 8000
- [ ] No process or port survives a passing, failing or timed-out run, on all
      three operating systems
- [ ] The drawer shows a ticket's cases and plan approval shows the count
- [ ] Acceptance is its own gate row, distinct from `test`
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

A generated ticket (one with a `needs_examples` key, not flagged `unanchored_criteria`) now gets acceptance cases before its first attempt. When it starts with no `<gates.acceptance_dir>/<ticket>.yaml` on the default branch, the planner's backend runs a read-only authoring pass (`services/planner/acceptance.py`, prompt `acceptance.md.j2`) with the ticket, the spec and the evidence inventory, and answers with YAML cases or `inexpressible`. Code checks the answer (every item but the test-command one covered, `http` cases only with a start command, command `argv` only from the implementer's commands; one retry), and SpoolHQ commits the file as `spool: <ticket> acceptance cases` from a throwaway worktree (`services/git/direct.py`) before the ticket's worktree exists. Because the pass takes an agent, `start()` opens the run row and returns, and the worker does the pass, the commit and the worktree. An inexpressible item, an invalid file on main or a pass that fails holds the ticket in `awaiting_approval` naming the item; approving it sends the ticket back to `ready` (new transition). A failed commit blocks it.

Cases are exactly two kinds (`services/gates/cases.py`, ruamel safe loader, strict pydantic): `http` (method, path, optional body, status, optional `json` subset matched field by field, lists exactly, booleans never equal to numbers) and `command` (argv, exit code, stdout substring). The `acceptance` gate (`services/gates/acceptance.py`) is its own row after `smoke`, added first in `builtin_gates` so it also runs on the merged code. Its outcomes are passed, failed, `skipped` when install or smoke failed, `error` for an invalid file, and `not_checked` with no cases or `unanchored_criteria`. For HTTP cases it binds a free port, starts `gates.acceptance.start` or `commands.start` with the port as last argument, waits up to 60 s, runs the cases, stops its own process tree (`services/gates/tree.py`: a POSIX session, on Windows a Job Object joined while the process is suspended), and fails if anything still listens on the port. The policy step refuses any change under `gates.acceptance_dir` since the merge base ("The agent changed its acceptance cases: <file>") and sends the attempt back. The implementer's prompt names the file. The API adds `acceptance_cases` to the ticket list and `acceptance` (path, text, count, error) to the detail. The drawer shows the file, and the ticket rows show the count, during plan review too. A template may set `acceptance_dir`.

Decisions 574–584: one file per ticket with `item` per case (574); authoring only for generated tickets, deferred to the worker (575); SpoolHQ's commits made in a throwaway worktree (576); inexpressible holds, approval releases to `ready` (577); any change under the folder is refused (578); gate placement and outcomes (579); the runner's own process-tree teardown (580); port released means nothing accepts a connection, since TIME_WAIT refuses a bind (581); command cases limited to the implementer's commands (582); list counts read the checkout (583, a `shortcut:`); the 8000 fixture (584).

Measured on the dogfood sim-dashboard plan (the T69 measurement's 11 generated tickets, repo at `Add input data`, codex-cli with `gpt-6-luna`, `start: just start` added in memory as the template now declares it): **2 of 11 are expressible**. T04 got 1 HTTP case, T06 got 3. Nine stop at `awaiting_approval`:
- UI items, which neither kind can check: T08, T09 and T10 (dashboard text, view labels, table statuses).
- Documentation: T11 (names SQLite).
- Internal behaviour with no interface named: T01 (the model holds 15 samples), T02 (parsing reports 15 rows) and T03 (the sync imports rev1–rev3).
- An HTTP criterion with no path or field names: T05, the "returns 200 and identifies both revisions" example, refused for exactly that reason.
- One that needs state first: T07 (an updated demand, but one request per case).

T04's case, for "A revision response includes the assessment threshold `15 mm` and assessment ceiling `50 Hz`":

```yaml
- name: revision response reports the 15 mm threshold and 50 Hz ceiling
  item: 1
  http:
    method: GET
    path: /api/projects/Bracket/revisions/rev1
    status: 200
    json:
      assessment:
        threshold: 15
        ceiling: 50
```

Its path and field names are not in the ticket: the pass chose the interface, which the implementer must then match. Follow-ups, not done here: the planner should name the interface (path, command, field) in each criterion, or the cases fix what the ticket left open; and UI and documentation items will hold every frontend ticket until there is a way to mark an item as checked by the reviewer only.

Teardown is tested by `test_no_process_or_port_survives_a_run` (passed, failed, timed out, a child left after its parent's normal exit, an app that never answers) and the concurrent-runs test with 8000 held, on every OS in CI. Linux passed locally. The Windows Job Object path can only run on the Windows runner. Correction: the feature commit 8d4dfb6's Daemon tests run (47554445466) failed on Windows and macOS. The green run on every OS, and so the Windows teardown evidence, is the follow-up fix ba4ad71 ("wait for a launcher's server; CRLF-proof acceptance tests"), Daemon tests run 47555636335.

Not done: no CLI command or button to write a ticket's cases ahead of its run (the drawer shows them once they exist, and you may commit a file yourself); cancelling a run during the authoring pass takes effect after the pass, since `_begin` has no flags yet.
