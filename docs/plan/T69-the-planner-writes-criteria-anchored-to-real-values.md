### T69 · The planner writes criteria anchored to real values

A "Done when" item is only checkable if it names a concrete expected value, so the planner takes those values from wherever this project has them and says so plainly when it has none. *Depends on: T15 · 3.5 h*

- Why: dogfood run 2's plan said "handle incompatible revision pairs with a clear client error", which wrong code satisfies; the hand-written plan said "comparing rev1 to rev2 for Bracket returns 200 with a peak delta of +2.1 mm". The difference was that one planner had the files in front of it.
- An evidence-source service collects, for one project and in this order, the concrete values a planner could anchor criteria to: (a) declared sample data, from the template contract's optional `sample_data` path, set at creation as project.yaml's optional `context.sample_data_dir`: each file's path, headers or top-level keys, row or record count, and first and last few records; nothing is guessed when neither is declared; (b) worked examples in the spec, which already reach the planner through `CONTEXT.md` (a prompt requirement only); (c) for an existing repo with a test command, the literals its own test files already assert.
- The inventory is trimmed least useful first, like the code map, counted against the context budget, and reaches the planner prompt as its own escaped block capped by `context.evidence_chars` (0 turns it off). A project with no sources has an empty inventory, which is valid.
- The planner prompt requires every ticket touching data, an endpoint that reads it, or any behaviour with a determinable result to carry at least one "Done when" item stating a concrete expected value, written as an assertion, taken from the inventory or the spec's worked examples and never invented. It carries two worked examples and two counter-examples from the run above. With no values for a ticket the planner says so in a per-ticket `needs_examples` field instead of writing a vague criterion.
- Plan review gains the problem code `unanchored_criteria`, per ticket, only where values exist: the evidence inventory is non-empty and the ticket's scope names something it covers (the sample-data folder, a data file, a column or key, a test file or the module it tests), while no "Done when" item contains a number, a quoted string or a backtick or bold span (ticket ids never count). An empty inventory flags nothing. The rule is deliberately simple; it is a prompt for the human, not a proof.
- `unanchored_criteria` does not block approval: the Tickets tab's plan banner lists the affected tickets with their `needs_examples` text, and the flag is stored on the ticket and survives approval, like T67's `not_checked`.
- Out of scope: running these criteria (T70), any UI beyond the banner's list, other approval-rule changes, and asking the user interactively.

Done when:

- [ ] A project with declared sample data produces an inventory that reaches the planner's prompt
- [ ] A project with no sample data and no test command plans successfully with an empty inventory
- [ ] An existing repo's own asserted literals appear in the inventory
- [ ] A plan whose ticket has only prose criteria is reported as `unanchored_criteria`, naming the ticket, and can still be approved
- [ ] The planner's `needs_examples` text for a ticket is shown in the plan banner and survives approval on the ticket
- [ ] The evidence block honours its cap and notes what was trimmed
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

The planner now gets an evidence inventory and is told to anchor criteria to it. `services/planner/evidence.py` collects, most useful first, the files under `context.sample_data_dir` (path, headers or keys, row or record count, the first and last three records; CSV, TSV, JSON, JSONL, otherwise lines) and, for a repo not made from a template that has a test command, the literal-bearing assertion lines in its tracked test files (`gates.test_paths`). Only files that resolve inside the declared folder or the repo are read; binary or files over 5 MB are listed but not read. The block is escaped, capped by the new `context.evidence_chars` (default 8,000, 0 = off) and by what the spec and code map leave of `context.max_chars`, and whole sources are dropped from the end with a note naming them. The template contract gains `sample_data`, copied to `context.sample_data_dir` at creation.

The planner prompt gains a "Criteria anchored to real values" section with two worked examples and two counter-examples from dogfood run 2, and an optional per-ticket `needs_examples`, stored in the ticket's frontmatter. `services/planner/criteria.py` adds `unanchored_criteria`: the title and body above `## Done when` contain a checkable word (endpoint, CSV, returns, count, validation, `GET`…) and no "Done when" item but the test-command one contains a number not glued to a word or a quoted string. It is reported as a plan warning (`PlanOverview.warnings`, the API's `warnings`), never a blocking problem; the Tickets tab banner lists those tickets with the `needs_examples` text. Drafts get `unanchored_criteria: true` when written, recomputed at approval so edits count, and the flag stays on the approved ticket.

Decisions:
- Detection is deliberately simple and its weakness is accepted: it cannot tell a meaningful value from an incidental one (`1.5 hours` counts) and it misses values written only in backticks, bold or as ticket ids (`next_ready()` returns T01). It is a prompt for the reviewer, not a proof, which is why it never blocks approval.
- Warnings are a separate list rather than problems with a severity, so every existing "problems block approval" path stays as it was.
- The stored flag is recomputed at approval rather than frozen at planning, so a ticket the user anchored while reviewing is not left marked.
- Test literals are collected only for projects without a template: a generated project's tests are the template's, not values the project vouches for.
- "No test command" cannot reach planning (it already stops with `NO_TEST_COMMAND`), so the empty-inventory case is tested on the service with no test command and end to end on a project with no sample data and no test files.

Re-validating dogfood run 2's sim-dashboard plan flags 8 of 11 tickets (T01, T02, T05, T06, T07, T09, T10, T11); T03, T04 and T08 pass on the spec's 50 Hz and 15 mm values. On SpoolHQ's own 76 plan files the rule flags 35; 3 are clear false positives (T06, T67, T69, whose values sit in ticket ids, bold or backticks) and about 4 are borderline (T47, T50, T62, T68).

Correction (after review): the checkable-word list is gone. `unanchored_criteria` now fires only when the evidence inventory is non-empty and the ticket's scope names one of its terms: the sample-data folder, a data file's path, name or stem, a column header or key (units dropped), or a test file's name or the module file it tests (`compare.py`), never a bare word. An empty inventory flags nothing. Backtick and bold spans now count as values, and a ticket id (`T05`) never does. Re-validated: the dogfood sim-dashboard plan (with `sample_data_dir: Inputs`) flags 1 of 11 (T02); SpoolHQ's own plan flags 0 of 76, with or without its own test-literal evidence.

Follow-up (unticketed, third version of the rule): detection is gone, replaced by a declaration. The planner must give every ticket either a "Done when" item with a literal or a non-empty `needs_examples` saying why no value applies. The prompt states this with a worked example of each. `unanchored_criteria` now means "neither". Evidence-term matching (`names_term`, `Source.terms`, `evidence_terms`, `project_terms`) is deleted from code and docs. The literal detection is unchanged: backtick and bold spans count, a ticket id never does. The evidence inventory still feeds the prompt and nothing else. Its sample-data part is cached per folder, keyed on each file's path, mtime and size, and re-read when any of them changes or a file is added or removed. The `shortcut:` comment is gone with `project_terms`, since plan review no longer reads the inventory at all.

Decisions:
- Scoped to generated tickets through the frontmatter key itself: `render_draft` always writes `needs_examples`, as `''` when the planner gave none, and a ticket file with no `needs_examples` key is exempt. Hand-written tickets and those older than the rule have no key, so the rule is not applied retroactively. This exemption is deliberate.
- A ticket the user writes by hand inside a generated plan is exempt too, by the same rule. Adding the key opts it in.
- Only the sample-data part of the inventory is cached. Test literals depend on `git ls-files` and are re-read on each planning run, which only happens when a plan is generated.
- Still never blocks approval. The flag is recomputed at approval, so a ticket the user anchored stops being marked.

Measured: a freshly generated plan for the dogfood sim-dashboard spec (codex-cli, repo at its pre-T01 commit, `sample_data_dir: Inputs`) flags 1 of 11. The flagged ticket is T11, a documentation ticket with prose criteria and no reason given. The planner set `needs_examples` on none of the 11, and the other 10 each carry a literal (`Bracket` `rev1` → 200, `15 mm`, `0–50 Hz`). SpoolHQ's own 76 plan files flag 0: none carries a `needs_examples` key.
