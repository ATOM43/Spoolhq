### T69 · The planner reads the sample data

Acceptance criteria with real values in them, because prose criteria are satisfiable by wrong code. *Depends on: T15 · 3 h*

- Before planning, the planner is given an inventory of the project's sample
  data: for each file, its path, its headers, its row count, and the first and
  last few rows, inside the context budget and trimmed like the code map.
- The planner prompt requires that every ticket touching that data carry at
  least one Done-when item containing a literal value derived from it, and that
  such items be written as assertions rather than intentions. The prompt
  carries two worked examples and two counter-examples, taken from this run:
  "handle incompatible revision pairs with a clear client error" against
  "comparing rev1 to rev2 for Bracket returns 200 with a peak delta of +2.1 mm".
- Plan validation gains a check: a ticket whose scope names a file under the
  sample-data directory, or an endpoint that reads it, and whose Done-when
  items contain no literal from the inventory, is reported as the problem
  `unanchored_criteria` with the ticket id. It is a problem, not a hard
  failure: it surfaces in the Tickets tab's plan banner and blocks
  `plan approve` like any other problem, and the user can override by editing
  the ticket.
- Anchored items are written so each maps onto one of T70's two stack-neutral
  case kinds: an HTTP request with an expected status and response, or a
  command with an expected exit code and output. The planner never names a
  test framework or a language.
- The planner's own prompt file stays editable per project, as T15 set up.

Done when:

- [ ] Given the simulation-dashboard spec and its `Inputs/`, the generated plan
      contains at least one literal value from the CSVs in each ticket that
      touches them
- [ ] A hand-written plan whose comparison ticket says only "handle
      incompatible pairs with a clear error" is reported as
      `unanchored_criteria` naming that ticket
- [ ] The dogfood run's own plan, replayed through validation, is reported with
      `unanchored_criteria` on at least the comparison, demand-origin and
      revision-ordering tickets
- [ ] A ticket the user edited to add a literal value validates clean
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
