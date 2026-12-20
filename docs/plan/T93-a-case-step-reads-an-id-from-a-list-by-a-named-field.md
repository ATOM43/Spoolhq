### T93 · A case step reads an id from a list by a named field

A `before` step may carry a `select` block that picks the one element of its list response matching a flat `where`, and binds one field `as` a name later steps use as `{{name}}`, so items declined because their id is only in a list response can have cases. *Depends on: T92 · 4 h*

- A structured block, not a longer `{{...}}` syntax: no parser, no expression, no operator, index or wildcard.
- Exactly one element must match by T92's object rule, or the case fails naming the count and the `where`.
- A bound value goes into a body as its own JSON type and into a path percent-encoded as one segment; one with a control character is refused; it never reaches `json`, `method` or a command's `argv`.
- The authoring check refuses a bare `{{stepN.id}}` on a list route with a pointer to `select` instead of declining the item; other decline reasons are unchanged. The prompt documents `select` and the uniqueness requirement.
- New decisions narrow 603.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §1 (13 of 35 declined items) and proposal F.

Interface:

- Case step field `select: {where: {<field>: <literal>, …}, field: <field>, as: <name>}` on a `before` step; `{{<name>}}` in any later step's `path` or as a whole `body` value of the same case.

Done when:

- [ ] A step selecting one item by a field fills that item's id <!-- check: gate:test -->
- [ ] Zero or two matching items fail the case with the count <!-- check: gate:test -->
- [ ] `check_answer` accepts a selector on a list route and still refuses a bare `{{stepN.id}}` there <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

## Progress

`services/gates/cases.py` adds `Select` (`where`, `field`, `as`) on a new `BeforeStep`; the last request has no `select` (it would bind nothing). The parse refuses: an empty or nested `where`, an `as` outside `[a-z][a-z0-9_]*`, bound twice or named `stepN`, a `{{name}}` no earlier step binds, a `{{name}}` inside a longer body string, and one in `json`. `load_yaml` reads `{{name}}` quoted or not, like `{{stepN.id}}`. `services/gates/acceptance.py`: `select_value` applies the block (list only, exactly one match by `subset_mismatch`, field present, a string, number or boolean, no control character) and `fill` substitutes bindings, a whole body value as its JSON type, a path value percent-encoded with `quote(safe="")`. Decision 669.

`services/planner/acceptance.py`: a bare `{{stepN.id}}` on a declared list route is now an invalid answer whose message points at `select`, so the one retry can fix it, instead of declining the item. A literal integer `id`/`*_id` in a `where` counts as an unfixed literal id (605). The other decline reasons are untouched. The authoring prompt documents `select` with one example, the exactly-one rule and that `where` must pick a row the fixture data makes unique. Decision 670. The ticket brief named `planner/criteria.py` as where items are declined; the decline is in `planner/acceptance.py` (`_id_from_list`), which uses `criteria.list_routes`, unchanged.

**Grammar, as built.** `select` only on a `before` step; response must be a JSON list. `where`: 1–10 pairs, field → string/number/boolean/null, no object or list. Match: every pair present, equal and same type; exactly one element, else fail with count and `where`. `field`: present, a string, number or boolean (`null`, object, list fail). `as`: `[a-z][a-z0-9_]*`, unique per case, not `stepN`. Use: `{{name}}` in a later step's `path` (encoded) or as a whole `body` value; nowhere else.

**Where substitution happens.** `fill` is called on exactly three things: each step's `path` (bindings and step ids, percent-encoded), each step's `body` (whole-value bindings, step ids), and the last request's `json` with no bindings passed (a `{{name}}` there is refused at parse anyway). Not touched: `method` (a `Literal`), `where` (compared literally), `status`, a command case's `argv` and `stdout` (`_run_command` never calls `fill`; a test prints `{{bracket_id}}` literally), the `start` command, headers (none are sent) and the log. Bindings live in one dict per HTTP case and die with it.

**Re-score on the dogfood plan.** The authoring pass (codex-cli, `gpt-6.3-astra`, read-only, nothing committed) re-ran T04–T11 of sim-dashboard-detailed-local. Of the 19 format-limited declines, **6 now get cases**, all from the 13 list-id ones: T06 #2, T08 #1–#4, T09 #1 (estimate: 13). **13 stay declined**: the 6 fixture-file items (T04 #3–#5, T05 #3, T09 #3, T11 #3), out of scope; T07 #1, #2, T10 #1, #2 and T11 #4, because the merged app's `GET /api/projects` omits `id` (`ProjectRead` has only `name` and `component_count`, against T06's declared `[{id, name, component_count}]`), so no project id can be selected: an app defect, not the format; T09 #2, whose row sits in a list nested inside the matrix object, which `select` doesn't reach (no paths, by design); T10 #4, which also needs a fixture file edited. Caveats: T08's and T09's new cases select `id` from `GET /api/projects` as declared, so against today's app they would fail until that field exists. A run is not repeatable: T06 #3, covered before, came back declined (no detail text to assert).
