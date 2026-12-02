### T70 · Acceptance tests land before the implementer

The implementer is judged by tests it did not write and cannot change. *Depends on: T67, T69 · 3.5 h*

- After `plan approve`, and before the first attempt of each ticket, the
  planner's backend runs once more in a test-authoring pass: it turns that
  ticket's Done-when items into declarative black-box cases in YAML, under
  `gates.acceptance_dir` (default `tests/acceptance/`). Never tests in the
  project's own language or framework: that would make SpoolHQ know every
  stack it supports.
- A case is exactly one of two kinds. An **HTTP case**: method, path, body,
  expected status and expected response subset. A **command case**: argument
  list, expected exit code and expected stdout match. Values are anchored to
  the project's sample data, per T69.
- SpoolHQ ships the runner for those two kinds and nothing else. For HTTP
  cases the runner starts the app with the template's declared `start`
  command (T67), waits for `gates.acceptance.base_url` to answer, runs the
  cases and stops what it started. `start` is required only when a ticket has
  HTTP cases; command cases need no server and run in the worktree with no
  shell.
- `gates.acceptance.start` (an argument list) is only an override, for a repo
  with no template, matching how T43 pre-fills the other stack commands. When
  set, it is used in place of the declared `start`.
- The same cases are the yardstick when the implementer's model is swapped,
  which is why they must not be language-specific.
- Those tests are committed to main by code, not by the agent, before the
  ticket's worktree is created. The commit message names the ticket.
- The context pack tells the implementer the acceptance tests exist, where they
  are, and that it must make them pass without editing them.
- The test guard is extended: ANY change to any file under
  `gates.acceptance_dir` — a changed expected status, a field dropped from an
  expected subset, a widened stdout match, a deleted case, an emptied or
  deleted file, an added file — fails the policy step with "The agent
  changed its acceptance tests: <file>" and returns as a retry. This is the
  same shape as T42's agent-settings rule and reuses it.
- The acceptance tests are run as their own gate, reported separately from
  `test`, so "the ticket's own criteria fail" is distinguishable from "the
  suite regressed".
- A ticket whose acceptance tests cannot be authored — the Done-when items are
  not expressible as an HTTP or command case — fails the authoring pass and the ticket goes to
  `awaiting_approval` with the reason, rather than running unguarded.
- The user can edit the acceptance tests before the ticket runs; the Tickets
  tab shows them in the ticket drawer, and the plan-approval step shows the
  count per ticket.

Done when:

- [ ] For a fixture ticket, the acceptance tests exist on main before the
      worktree is created, in a commit SpoolHQ made
- [ ] An implementer diff that edits a file under `tests/acceptance/` is
      refused and retried, with the file named
- [ ] An implementer diff that deletes or empties an acceptance case file is
      refused
- [ ] An implementer diff that loosens an expectation while leaving the file
      present and non-empty — a changed expected status, a field dropped from an
      expected subset, or a widened stdout match — is refused, with the file
      named
- [ ] The runner passes and fails fixture HTTP and command cases correctly,
      starting the app with the declared `start` command, and leaves no process
      it started running
- [ ] A ticket with only command cases runs them with no `start` declared; a
      ticket with HTTP cases and neither `start` nor `gates.acceptance.start`
      fails the authoring pass with that reason
- [ ] The Gates panel shows acceptance failures as their own row, separate from
      `test`
- [ ] A ticket with an untestable Done-when item stops at `awaiting_approval`
      naming the item, and never runs
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
