### T99 · A passing case tells the reviewer, and a changed file can be read in full

An item with a passing acceptance case reaches the reviewer as checked by the gates whether or not the plan carries `check:` markers, the reviewer may read a changed file in full as evidence and must before a `not_checked` on it, and the `not_checked` block message assigns no blame. *Depends on: T72, T90 · 2 h*

- A passing case marks the item gate-checked, markers or not, in the one place `gate_checked` lives: item has cases and the acceptance gate passed → gate-checked, result stands; item declined by the authoring pass → ordinary reviewer item (T90); acceptance gate failed → rejected before review, unchanged.
- Reviewer prompt: a changed file may be read in full at the reviewed commit and a line range or symbol in it is evidence under decision 635; before returning `not_checked` for an item about a changed file the reviewer must read it; an absence item ("no longer references X") is judged from the file's content. 635's rule that evidence names a changed file with a location stays.
- Where an item is gate-checked, name the gate and the case that proved it, in the reviewer's context, `spool` and the Review tab.
- The `not_checked` block message states what could not be verified and lists the ways forward (reword the item, add a case, unblock with a note), without assigning blame.
- Out of scope: T72's verdict computation, the evidence rule itself, decision 637's blocking, the matcher, `select`, the planner's markers, the authoring pass; the reviewer re-running gates.

Done when:

- [x] An item with a passing acceptance case is gate-checked for the reviewer whether or not the plan has `check:` markers, with T15's item 3 asserted by name
- [x] Declined items stay ordinary reviewer items, and a failing acceptance gate still rejects before review
- [x] The reviewer prompt permits reading a changed file in full as evidence and requires it before a `not_checked` on that file
- [x] An absence-style item is explicitly covered
- [x] Decision 635's requirement that evidence names a changed file is intact
- [x] The reviewer's context, `spool` and the Review tab name the gate and case behind each gate-checked item
- [x] The `not_checked` block message assigns no blame and lists the ways forward
- [x] Plan.md, the T99 file and the totals are updated, with T99 before T94
- [x] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

**2026-12-20.** `gate_checked` (`services/gates/runner.py`) takes the ticket's cases and returns a `GateCheck(passed, gate, cases)` per item: a named command first, then a declined item is left out, then an item with a case when `acceptance` passed, then `gate:<name>`; a marker plan and a marker-free plan give the same mapping (686). The run loop reads the declined items and the cases from the worktree's case file in one call, `review_cases` (replacing `declined_items`). `services.review` reads the check through a `GateCheck` protocol, since it may not import `services.gates` (687). The prompt's mark and the item's reason read `checked by the gates: acceptance passed, case "…"`; `spool review` now prints that reason for a met gate item too, and the Review tab already shows every item's reason (its test asserts it).

The reviewer prompt gains three rules (688): a changed file may be read in full and a range in it is evidence as a hunk is; read that file before a `not_checked` about it; an absence item is judged from the file's whole content. `plan_problem` names what could not be verified and the three ways forward, with no blame (689).

Measure: 8 items across both dogfood plans are now gate-checked that were not (`sim-dashboard-detailed-local` T05 2, T06 1 and 3, T07 3, T10 3, T11 2, T15 1 and 3; `sim-dashboard` has no case files, and neither plan has markers). T15's attempt 1, replayed through the new code with its stored gates, its branch's case file and its recorded reviewer answers, is `approved`; its branch's `smoke.js` has no `items` reference and asserts `Bracket`. A case may check less than its item says: T15's item 3 case checks the smoke output, not the absence of `items`, and the case's result stands for the whole item. No new dependencies.

**2026-12-20, follow-up: the reviewer could not read on Codex.** A live T15 review on `codex-cli` said "the full smoke.js was unavailable through the permitted file-reading tools". Codex has no `Read`, `Glob` or `Grep`; the prompt named them and said it "cannot … run commands", so its one `exec` ran nothing. Its read-only sandbox reads the worktree (`cat`, `sed`, `rg`) but not git, whose `.git` points into the main repo, outside the readable roots; that stays closed. The worktree was clean and at the reviewed commit.

The reviewer prompt's reading instruction now depends on the backend (690): Claude keeps `Read`, `Glob`, `Grep`; Codex reads with read-only shell commands, "Read files directly, do not use git", and doesn't run the project's commands. The Codex parser turns an `exec` that ran no command into a tool call and result (the Run tab's tool row), and the runner writes a `spoolhq.note` line after it in `transcript.jsonl`, the reviewer's only record (691). The implementer needed no change (692): its git works; of its 10 `git show` calls in that run, 9 succeeded and 1 named a file the ticket had deleted. The planner and ticket-drafting prompts carry the same Claude-only wording and are wrong on Codex too; not changed here.

Live check: the full reviewer prompt on T15's reviewed commit (`5178b39`, a temporary worktree, removed after), on the project's reviewer (`codex-cli`, `gpt-6.2-sol`), with item 3 left to the reviewer rather than gate-checked. It ran `nl -ba frontend/scripts/smoke.js` (320 lines) and `rg` over the other changed files, no git, and returned item 3 `met` with `frontend/scripts/smoke.js:1-320`; verdict `approved`.

**2026-12-20, follow-up: the planner and drafter read on Codex too.** `planner.md.j2` and `ticket-draft.md.j2` had the reviewer's mismatch, and this project's planner runs on Codex. They now take `shell_reads` the same way and use the reviewer's Codex wording without its git sentence: they run in the repository itself, where git works under the read-only profile, so "not available" would be false (693). The running daemon (started 22:07:40, before the template change) failed run 25's review with "undefined variable 'shell_reads'": it reads templates from disk but kept the old `reviewer.py` in memory. All three templates now fall back to Claude's wording when the variable is missing; that process still needs a restart to get the Codex wording.
