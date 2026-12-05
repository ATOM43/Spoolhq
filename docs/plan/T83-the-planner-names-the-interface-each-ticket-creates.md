### T83 · The planner names the interface each ticket creates

Make every generated ticket name the route, command or field names it creates, so a criterion can be asserted before it is built and the implementer doesn't design the API. *Depends on: T69, T70 · 3 h*

- The planner's output gains an `interface` per ticket: the HTTP routes it adds or changes (method, path, request and response fields), the CLI commands it adds (arguments, output shape), or `[]` for no external interface.
- The prompt makes choosing the interface the planner's job where the spec leaves a path or field open, with two worked examples from the dogfood plan (`GET /api/revisions/{id}` with its fields, and a ticket with no interface) and the counter-example "a revision response includes the assessment threshold".
- The interface reaches the ticket file, the drawer, the implementer's context pack and T70's authoring pass.
- A generated ticket with no interface is the plan problem `undeclared_interface`, naming the ticket, listed in the plan banner and never blocking approval; one declaring no external interface is not flagged.
- An interface the user edited survives a re-plan and a re-approval.
- Out of scope: T70's case format, the acceptance gate, runner and guard, a UI case kind, and the implementer's prompt beyond carrying the interface.

Done when:

- [ ] Every generated ticket carries an interface, or an explicit "no external interface"
- [ ] The planner chooses a path or field name when the spec does not fix one, and states it
- [ ] The interface appears in the ticket file, the drawer and the implementer's context pack
- [ ] A ticket with external scope and no interface is reported `undeclared_interface` without blocking approval
- [ ] A user-edited interface survives a re-plan and a re-approval
- [ ] T70's pass produces a real case for a ticket with a declared interface
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

The planner's output has an optional `interface` per ticket (`PlannedTicket.interface`): one line per route or command, or `[]` for none. `render_draft` writes it as an `## Interface` section after `## Scope`, and `[]` becomes `No external interface.`. Because the section is part of the body, it reaches the drawer (rendered with the scope), the implementer's context pack, the acceptance pass and later plans' `<kept_tickets>` without new code paths. All of these escape it already (593). The planner prompt has a new section, "The interface each ticket creates": choosing the path and field names is the planner's job, with the `GET /api/revisions/{id}` example, a no-interface example and the "a revision response includes the assessment threshold" counter-example. The acceptance prompt gains one rule: a declared interface is the one to assert, even though the repo doesn't have it yet (595).

`undeclared_interface` (`criteria.interface_warnings`) flags a generated ticket (one with a `needs_examples` key) whose body has no non-empty `## Interface` section, naming it by id and title. It sits in the plan overview's `warnings` next to `unanchored_criteria`, never blocks, and the banner shows it as its own list (596). It doesn't guess "external scope" from scope words: a missing declaration is the signal, as in 534 (594). Re-plan and approval already keep the body of an edited ticket, and the tests confirm the interface survives both.

Decisions 593–596. Tests: `tests/services/planner/test_interface.py` (round-trip, warning, approval, edits that survive, the authoring pass given the route), the context and planner prompt snapshots, and the banner and drawer tests.

**Measured** on the dogfood sim-dashboard spec: repo at `Add input data` (c8cbabb), codex-cli `gpt-6-luna`, scratch copy of T69's workspace, `start: just start` set in memory, `author_cases` run once per ticket, read-only. Nothing was tuned. The planner wrote **10** tickets this time (T69's run had 11). All 10 declare an interface: 4 with routes or a command (T03 CLI, T04, T05, T06), and 6 with none (T01 models, T02 parsing, T07–T09 UI, T10 docs). **1 of 10 gets a real case:** T05, with 2 cases on its declared `GET /api/revisions/compare`. 8 decline, and 1 pass failed:
- T01, T02: no external interface (declared).
- T03: its declared command `uv run … python -m app.cli import-inputs` isn't one the implementer may run (582), so no command case is allowed.
- T06: routes declared, but nothing gives a `project_id` or revision id to create a demand with.
- T07, T08, T09: browser-only UI. T10: documentation. All expected.
- T04: the pass failed twice on YAML: an unquoted `{{step1.id}}` inside a flow mapping. A case-format problem, out of scope here.

Follow-ups, not done: quote or reject `{{…}}` in flow YAML (T04); let a declared CLI command be a case when the project's commands don't cover it (T03); give the pass the ids that sample data creates (T06). T05's cases assume integer ids `1` and `2`, which the ticket doesn't fix.
