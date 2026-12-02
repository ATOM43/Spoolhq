### T70 · Acceptance tests land before the implementer

The implementer is judged by tests it did not write and cannot change. *Depends on: T69 · 3.5 h*

- After `plan approve`, and before the first attempt of each ticket, the
  planner's backend runs once more in a test-authoring pass: it turns that
  ticket's Done-when items into executable tests in the project's own test
  framework, under a dedicated directory the template declares
  (`gates.acceptance_dir`, default `tests/acceptance/`).
- Those tests are committed to main by code, not by the agent, before the
  ticket's worktree is created. The commit message names the ticket.
- The context pack tells the implementer the acceptance tests exist, where they
  are, and that it must make them pass without editing them.
- The test guard is extended: a diff that adds, changes, deletes or skips
  anything under `gates.acceptance_dir` fails the policy step with "The agent
  changed its acceptance tests: <file>" and returns as a retry. This is the
  same shape as T42's agent-settings rule and reuses it.
- The acceptance tests are run as their own gate, reported separately from
  `test`, so "the ticket's own criteria fail" is distinguishable from "the
  suite regressed".
- A ticket whose acceptance tests cannot be authored — the Done-when items are
  not testable — fails the authoring pass and the ticket goes to
  `awaiting_approval` with the reason, rather than running unguarded.
- The user can edit the acceptance tests before the ticket runs; the Tickets
  tab shows them in the ticket drawer, and the plan-approval step shows the
  count per ticket.

Done when:

- [ ] For a fixture ticket, the acceptance tests exist on main before the
      worktree is created, in a commit SpoolHQ made
- [ ] An implementer diff that edits a file under `tests/acceptance/` is
      refused and retried, with the file named
- [ ] An implementer diff that adds a skip marker to an acceptance test is
      refused
- [ ] The Gates panel shows acceptance failures as their own row, separate from
      `test`
- [ ] A ticket with an untestable Done-when item stops at `awaiting_approval`
      naming the item, and never runs
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
