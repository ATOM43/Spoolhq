### T94 · Cases the authoring rules refuse are withdrawn and shown

A case on main that breaks an authoring rule is withdrawn by code for the run, its item goes to the reviewer, and the withdrawal is shown. *Depends on: T90, T92, T93, T100 · 4 h*

- One pure function, `case_refusal` in `services/planner/case_rules.py` (gates can't import tickets), made of `check_answer`'s rules plus one: no `{}` in an expected `json`. `check_answer` uses the same rules.
- A file exactly as SpoolHQ wrote it loses every refused case; a file a person edited loses only those no correct work can pass.
- `acceptance_gate` runs the cases that are left and lists the rest as `withdrawn: <case>: <reason>`. An item left with neither a case nor `gate_asserts` counts as declined, so the reviewer judges it (T90); one with another case is partly covered (T100).
- An `acceptance.withdrawn` event and a phase line, once per case and reason in a run. The `integrate` event, `spool runs show`, the implementer's prompt, the drawer and a "Decided while you were away" section of the unattended summary name them.
- The second authoring answer drops a refused case instead of holding the ticket.
- The case file is never rewritten, and a case that only failed when it ran is never withdrawn.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §2, §4 and proposal C.

Interface:

- Event `acceptance.withdrawn` with `ticket`, `case`, `item`, `reason` and `user_edited`.
- `AcceptanceView.withdrawn`: `[{case, item, reason}]`.

Done when:

- [x] A refused case in a SpoolHQ-written file doesn't run, uses no attempt, and its item goes to the reviewer
- [x] In a file a person edited, only impossible cases are withdrawn, and the event says a person edited the file
- [x] A case that only failed when it ran is never withdrawn
- [x] A withdrawn case never counts as a pass, and the case file never changes
- [x] An expected response holding `{}` is refused
- [x] One bad case in the second authoring answer no longer holds the ticket
- [x] The run log, `spool runs show`, the drawer and the unattended summary name each withdrawal with its ticket, case, item and reason
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

- `planner/case_rules.py` holds the moved rule helpers, `case_refusals` (every rule a case breaks, so the retry still gets them all) and `case_refusal` (one, an impossible one first). `runloop/acceptance.py` `withdraw` splits a file's cases and is used by the gate, the reviewer's inputs, `spool review`, the prompt, `prepare_cases` and the API. `runloop/withdrawals.py` records and reads the events.
- Names and reasons are cut and kept to one printable line, so a case name can't fake a line of output or push an event past 64 KiB; the summary lists fewer than 50 when it would.
- The id rule no longer uses `urlsplit`, which raises on a path like `//[`: on a file from main that would have failed the run.
- Tests: the rule table; runs with the fake agent for each kind of item, an edited file, a file changed on main mid-run, three attempts and 60 withdrawals; both authoring answers; the API, the CLI and the drawer. With `withdraw` withdrawing nothing, 11 of them fail.
- On a clone of sim-dashboard-detailed-local, 21 case files with 11 cases, all as SpoolHQ wrote them: 0 would be withdrawn. No real agent ran and the app wasn't opened.
- Decisions 729–732.
