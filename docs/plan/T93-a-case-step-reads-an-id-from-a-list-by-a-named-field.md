### T93 · A case step reads an id from a list by a named field

`{{stepN[description=Bracket].id}}` reads the id of the one list item whose field matches, so items declined because their id is only in a list response can have cases. *Depends on: T92 · 4 h*

- The selector matches exactly one item, or the case fails naming how many matched.
- The authoring prompt and `check_answer` allow the selector where decision 603 refuses `{{stepN.id}}`; a bare `{{stepN.id}}` on a list route is still refused.
- A new decision narrows 603.
- Reasoning: [automatic-block-resolution.md](../design/automatic-block-resolution.md), §1 (13 of 35 declined items) and proposal F.

Interface:

- Case placeholder `{{stepN[<field>=<value>].<field>}}`, valid in any later step or expectation of the same case.

Done when:

- [ ] A step selecting one item by a field fills that item's id <!-- check: gate:test -->
- [ ] Zero or two matching items fail the case with the count <!-- check: gate:test -->
- [ ] `check_answer` accepts a selector on a list route and still refuses a bare `{{stepN.id}}` there <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->
