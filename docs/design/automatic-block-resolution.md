# Where automatic block resolution belongs

An analysis, not a plan. It changes no product code, adds no ticket files and no rows to `Plan.md`. The ticket proposals at the end are for a person to accept or drop.

**The short answer.** Build no general resolver. In the recorded history, 19 blocks, five came from an artifact SpoolHQ generated. Three of those five are already gone, fixed upstream by rule and configuration changes. The two left are one acceptance case and one `allow_deletions` list. Plain code can settle the case, before the implementer runs, and with a smaller fix to the matcher the case passes as written. The `allow_deletions` list widens the ticket's limits, so only a person may change it. Nothing in the history needs an LLM to judge a block, and every option for one adds a judge that can be talked round.

## 1 · The block population

Source: the `run.status` events with `to: blocked` in every `state.db` on this machine. That is `~/spoolhq-projects/*/.spoolhq/state.db` plus the archived dogfood run 1 (`~/spoolhq-old/2026-12-01-sim-dashboard-run1`). Each block was classified from its attempts' `gates.json`, the gate logs, `review.json`, the agent transcripts, and the notes the user wrote when unblocking. Runs 1 and 2 predate T71, so they have no `attempts.failure` class; their cause was read from the logs.

| # | Project · ticket | Block reason (shortened) | Cause | Class |
|---|---|---|---|---|
| 1 | run 1 · T01 | gates failed after 3 retries: just lint (ruff `line-too-long`) | SpoolHQ loop bugs: gate feedback, and commands the implementer could not run; fixed in T54–T57 | d |
| 2 | run 1 · plan | planner run ended: usage_limited | provider limit | c |
| 3 | run 2 (sim-dashboard) · plan | planner run ended: usage_limited | provider limit | c |
| 4 | run 2 · T07 | gates failed after 3 retries: test guard | the planner's `allow_deletions` missed the test files of code the scope told it to remove; the user widened it and unblocked | a |
| 5 | run 2 · T08 | gates failed after 3 retries: just lint | Prettier, inside `just lint`; there was no format repair yet and no declared `format` | a |
| 6 | run 2 · T09 | gates failed after 3 retries: just lint, just test | Prettier as in 5, **plus** a frontend test that kept failing for another attempt after the unblock | b (mixed with a) |
| 7 | spoolhq · T29 | the reviewer asked for a person | the reviewer used the old `needs_human` way out, removed by decision 638 | d |
| 8–9 | local-model-check · T01 ×2 | reviewer error: no model is set for claude-code-cli | project setting missing | c |
| 10 | detailed-local · plan | acceptance cases written for 0 of 22 tickets | the repo had untracked `Inputs/` and `docs/screenshots/`, so the cases could not be committed | c |
| 11–14 | detailed-local · T01, T01, T02, T03 | implementer error: "high demand", after the backend's own 5 reconnects | provider overload | c |
| 15–16 | detailed-local · T01 ×2 | implementer error: request exceeds the context size (24,576) | local model configuration | c |
| 17 | detailed-local · T10 | gates failed after 3 retries: test guard | attempts 1–3 also failed acceptance, which the agent then fixed; attempt 4 failed **only** on coverage, 98.8% against 99.4% under the old 0.5-point rule. T73's tolerance (1.0 points, decisions 640 and 647) would pass it | a (SpoolHQ's own gate rule) |
| 18 | detailed-local · T10 | no progress: attempts 6 and 7, lint (lint) | `ruff format --check` inside `just lint`, while the project declared neither `format` nor `format_check` (`gates.json`: `format: skipped`). The failure classed as `lint`, so the format repair never ran, and the codex implementer twice failed to remove two trailing blank lines. The user has since declared both | a (missing project command) |
| 19 | detailed-local · T11 | no progress: attempts 1 and 2, acceptance | an acceptance case that cannot pass (§6) | a |

**Counts (19 blocks):**

| Class | Count | Of which |
|---|---|---|
| (a) a defective artifact SpoolHQ generated | **5** | acceptance case 1 (T11) · ticket metadata `allow_deletions` 1 (T07) · missing project command 2 (T08, T10 #2) · SpoolHQ's own gate threshold 1 (T10 #1) |
| (b) the implementation was wrong | **1** | T09, where formatting was also part of it |
| (c) environment and setup | **11** | provider overload 4 · usage limit 2 · context window 2 · reviewer model not set 2 · dirty repo 1 |
| (d) other: SpoolHQ bugs since fixed | **2** | loop bugs in run 1 (T54–T57) · the reviewer's removed `needs_human` |

Counting only the 8 blocks that came from a gate or a review (rows 1, 4–7, 17–19): 5 were (a), 1 was (b) and 2 were (d).

**What the counts say:**

- **Three of the five (a) blocks can't happen on today's code and configuration.** T08 and T10 #2 now meet the format gate and its repair (decisions 628 and 632, and the user's later `project.yaml` edit). T10 #1 meets T73's tolerance. None of them needed a resolver; each was settled upstream by a rule.
- **Two (a) blocks remain open in kind:** T11, a case that can't pass, and T07, an `allow_deletions` list that doesn't match the scope.
- **No block in the history is a "Done when" item nothing can verify, or a plan naming an interface the project lacks.** Decisions 637 and 651 already stop those, at review and at plan approval.
- **Environment causes the most blocks (11 of 19).** A resolution that rewrites an artifact can't help with any of them. Four were one provider incident within ten minutes, and each blocked its ticket for good, because `agent_stopped` never retries an `error` outcome.
- **The rest of the T10 story.** It took seven attempts, but not seven formatting failures. Attempts 1–4 were acceptance and test failures the agent fixed, then a coverage rule that has since changed. Attempt 5 got a reviewer scope finding on a test file. Only attempts 6–7 failed on formatting.

**Is the history enough?** It is enough to rank causes, not to estimate rates. It holds 19 events across four projects; two of those projects predate failure classes, and only one (detailed-local) ran on today's loop. Treat the counts as a list of the failure kinds that have occurred, not as a distribution.

### The acceptance cases themselves (detailed-local, T01–T11)

The brief says about one ticket in ten has a working case. This project's files show a different problem, and it is bigger than broken cases:

- **41** "Done when" items, leaving out the `just test` item each ticket has. **6** are covered by a case and **35 are declined (85%)**.
- **6 of 11** tickets have no case at all. **4** have cases that passed on the merged work (T05, T06, T07, T10). **1** has a case that can't pass (T11).
- Of the 9 cases written, **1 can't pass**. The cases are mostly right; there are just very few of them.

Why the 35 items were declined:

| Reason | Items | What it is |
|---|---|---|
| The id is in a list response, and `{{stepN.id}}` can't read it (decision 603) | 13 | a limit of the case format |
| Internal behaviour with no route or command | 14 | correct: the reviewer and unit tests own these |
| Needs fixture files (a tmp `Inputs` copy, a broken CSV) | 6 | a limit of the case format |
| "The declared command is not allowed" | 2 | T11 item 1 says this of `uv run --directory backend python -m app.cli seed-demands`. Decisions 599 and 602 should allow that command token for token, so the reason looks wrong; not confirmed |

## 2 · The line

The test for automatic resolution has two parts. **It must be decided from the artifact alone, never from anything the implementer produced. And it must not lower the bar any judge applies.** A rule that reads only the committed case file and the ticket can't be gamed by an attempt: the implementer can't edit the file (`guards.edited_cases`), and its diff never enters the predicate.

| Change | Automatic? | Why |
|---|---|---|
| **Delete (withdraw) an acceptance case the planner wrote** | **Yes, by code only, and only for a structural rule that proves no implementation of the declared interface could pass it**, such as a case that breaks today's authoring rules. Never because it failed. | The predicate reads the case and the ticket, not the run, so failing work can't trigger it. A withdrawn case's item goes to the reviewer, which needs a changed file as evidence before it may say `met` (decision 635, `review/verdict.py`), so the item is still judged by someone. That safeguard needs one fix first (B below). |
| **Rewrite an acceptance case** | **Never.** | Code can't write a case. An agent writing a case after an implementation exists can fit it to that implementation, and then the case checks nothing. Re-authoring stays at plan approval, read-only against main. |
| **Drop or rewrite a "Done when" item** | **Never.** | The item says what the user asked for. Dropping one changes what "done" means, which is the user's call. Decisions 637 and 651 already block unverifiable items and name the fix. Allowed instead: moving an item's *check* from a withdrawn case to the reviewer (`diff`). That adds a judge rather than removing one. |
| **Change a gate threshold, command or project setting** | **Never.** | The precedent is set: waiving a gate "is a change to the gate, not a run setting" (decisions 517–521), and `spool coverage reset` refuses inside a run (645). The T10 cases show the right route: the coverage rule was changed by a ticket (T73), for every project, not loosened for one ticket. A missing `format` command may be *proposed* (E). |
| **Relax the reviewer's verdict** | **Never, and there is nothing to relax.** | Code computes the verdict (634); the reviewer states none. Relaxing it would mean changing `compute_verdict`'s rule for one ticket. |
| **Edit the ticket's scope, `allow_deletions` included** | **Never. Propose only.** | Widening scope is exactly what an implementer that wants to pass would ask for. T76 lists a test-guard refusal among the rules it never grants. T07's fix was right, but only a person may make it. |
| **Wait out a provider overload and try again** | **Yes, by code, as a pause.** | No artifact changes, so nothing gets easier to pass. It is the same move as a usage-limit pause (an `interrupted` attempt, never counted), and needs a structured signal from the backend (G). |

### A hole to close first: a declined item can be read as passed

`gate_checked` (`services/gates/runner.py:347`) maps an item marked `<!-- check: gate:acceptance -->` to the acceptance gate's overall result. `run_acceptance` returns `passed` when the cases it ran passed, however many items it declined. So an item that is both declined and marked `gate:acceptance` counts as met, and never goes to the reviewer. Decision 654 makes `acceptance` a valid gate name for any item. Detailed-local's tickets predate the markers and read as `diff`, so this did not bite here. But any withdrawal would widen it: the case goes, the remaining cases pass, and the item is met unchecked. **Fix this before withdrawing anything (proposal B).**

## 3 · Who decides

| Option | Verdict | Trade-offs |
|---|---|---|
| **Plain code, for causes it can detect from structure** | **Recommended, and the only automatic decider.** | Costs nothing, gives the same answer every time, and can't be argued with. It covers T11 (§6), cases written before today's authoring rules (597–605 tightened them repeatedly, and files written earlier stay on main), declined items still marked `gate:acceptance`, and an item with no check (already refused at approval, 651). Its weakness is reach: it only catches what can be written as a rule, and each rule is a ticket. |
| A separate triage agent | Rejected. | It sees the block and the artifacts, so it judges whether the judge is wrong, and in an unattended run nothing checks its answer. "This case is defective" from an agent reads the same as a good argument from the implementer. The history holds one block it could have settled, and code settles that one. It would also add a fourth LLM role against decision 008. |
| The reviewer, extended | Rejected. | It has seen the implementation, the one thing the decider must not see. And it is a judge of the work: letting it also void the criteria merges two roles that T72 deliberately pulled apart (634–637). |
| The planner, asked again for one ticket | Rejected as a decider. Possible later as a *proposer* in attended mode. | It could reword an item or write a new case, but only read-only against main, never the worktree, so it can't fit the case to the work. Even then its output is a new unvalidated artifact. A person accepts it, or it doesn't exist. |
| A person | Stays the decider for everything code can't prove. | What the user should get is a block that arrives with the exact proposed edit attached, so their part takes seconds, not a block they never see. |

## 4 · Where it hooks in

**Withdrawal of a structurally unpassable case:**

- **Where:** a pure function of `(case, ticket)` in the gates package, called from two places:
  1. `acceptance_gate` (`services/runloop/acceptance.py`). It sorts `found.cases` into cases to run and cases withdrawn. Withdrawn ones are reported like declined items, `withdrawn: <case>: <rule>`, so they never fail the gate.
  2. `prepare_cases`, which already reads `main_cases` before the worktree exists. It records the withdrawal once per run, as an event and a phase line, so it shows before any attempt.

  The planner's `check_answer` should call the same predicate, so new files never hold such a case (A and C share it).
- **Does it use an attempt?** No. It runs before attempt 1 and inside every gate run, with the same answer each time.
- **More than once per ticket?** It is evaluated on every gate run, but deterministically on the committed file. It is recorded once per run, per file digest. The ticket can't trigger it again or differently.
- **What stops it cycling with a retry?** It never starts a retry and never adds a case. The set of cases to run only shrinks, and only as a function of the file.
- **And T71's fingerprint?** A withdrawn case never fails, so it never enters a fingerprint. The no-progress rule is unchanged and sees only real failures.

**Waiting out a provider overload (G):** in `agent_stopped`, beside the `USAGE_LIMITED` branch. The attempt becomes `interrupted` and the run is `PAUSED` with a reset time, so it never counts against retries or the round cap (`this_round` skips interrupted attempts) and needs no fingerprint. It is bounded by `limits.max_usage_pause_h`, as usage limits are.

**Not recommended: resolving after a no-progress stop.** If it is ever built, it should be one automatic unblock per ticket. That would be a `pr_changes` attempt with a generated note, which starts a fresh round and history exactly as a person's unblock does (`ROUND_STARTS`), recorded `by: resolution`. A second stop on the same ticket then stays blocked. Nothing in the history needs it.

## 5 · Unattended and attended

| Resolution | Attended (`run.unattended: false`) | Unattended (T76, T80) |
|---|---|---|
| Withdraw an unpassable case (code) | Automatic. A phase line before attempt 1; the drawer marks the case `withdrawn` with its rule. | The same, and listed in the end-of-run summary. |
| Wait out a provider overload (code) | Automatic pause and resume. | The same. The run's `budget_minutes` counts working time only. |
| `allow_deletions`, a missing `format` command, an item's wording, a gate setting | The block names the exact edit as a proposal. The user accepts it, which applies the edit and unblocks with a generated note, or ignores it. | Never applied. The ticket stays blocked, the run moves on to other ready tickets (T76), and the summary lists the proposal. |

**The returning user** reads the existing unattended summary (`record_summary`), which gains two parts:

- **Decided while you were away**: each withdrawal, giving the ticket, case name, rule, and the item now with the reviewer, and each automatic pause and how long it waited.
- **Waiting for you**: each proposal, giving the ticket, the edit, and the evidence.

**Reversible.** A withdrawal changes no file: the case stays on main, so it is visible, and fixing it brings it straight back into the next gate run. A ticket that merged with a withdrawn case carries the case in its merge's `integrate` event, so `spool runs show` names what merged unchecked by a case and who judged that item instead. Nothing is rewritten in git, so there is nothing to revert.

## 6 · T11, worked through

`tests/acceptance/T11.yaml` holds two `http` cases for item 2 ("`?status=Open` returns 3 rows; `?status=Resolved` returns 0"). Each creates three manual demands in `before` steps, then:

- case 1 expects `json: [{status: Open}, {status: Open}, {status: Open}]`;
- case 2 expects `json: []`.

Items 1, 3 and 4 are declined.

**What happened.** On both attempts, case 2 **passed** and case 1 failed: `$: expected [{"status": "Open"}, …], got [{"id": 1, "component_id": null, "description": "Bracket", "status": "Open", …`. Both attempts failed the same way, so T71 stopped the ticket after two.

**Why case 1 can never pass.** `subset_mismatch` (`services/gates/acceptance.py:42`) matches objects by the fields they name, but "anything else, **lists included**, must be equal" (docs/gates.md). Inside a list, an expected object is compared by `==`, so each row would have to be exactly `{"status": "Open"}`. The ticket's own `## Interface` declares rows of `{...demand, component, history, latest}`, and every row carries the app-assigned `id` that decision 597 forbids a case to write. No implementation of the declared interface can produce the expected value. It is a defect in the artifact, and code can show it from the file and the ticket alone, before anything runs.

**What should have happened, with today's matcher.** By the rule "an expected `json` list containing an object can't pass, because lists compare by equality and declared rows carry app-assigned ids", code withdraws case 1 before attempt 1. Item 2 goes to the reviewer, with evidence required by 635, and case 2 keeps running as a check that `?status=Resolved` is empty. The ticket runs, and the first attempt reaches review instead of failing on a case. No attempt spent, no person needed. So yes: as the matcher stands, **the case should have been deleted (in fact never written) and its half of item 2 left to the reviewer.**

**What should happen, better.** Compare lists element by element: same length, same order, each expected object matched as a subset (proposal A). Then case 1 says exactly what item 2 says, three rows, each `Open`, and it is a correct, passable case as written. No existing passing case can start failing, since equal lists stay equal. The only cases whose result changes are those with objects inside lists, which today can almost never pass. It is a gate rule changed by a ticket for every project, as T73 changed the coverage rule, not a loosening for T11.

**Not determined:** whether attempt 2 returned exactly three rows. The failure line cuts the response at 80 characters (`json.dumps(actual)[:80]`), and `acceptance.log` holds the same cut line. So it is unproven that T11 would have passed under A. A would also make the gate report both lengths and the first index that differs.

## 7 · Upstream or downstream

**Upstream wins.** The reasoning:

1. **The history agrees.** Every (a) block that is gone went away through an upstream rule or a configuration change: the format gate and its repair, the template declaring `format`, and T73's coverage tolerance. None went through a resolver.
2. **Downstream, a resolver can do one thing safely**, which is withdraw a case code proves unpassable. That is the upstream authoring check, run later. It belongs in `check_answer` first, and at run time only for files already on main.
3. **The larger problem is that acceptance checks so little:** 85% of items are declined. Of the 35, 19 are limits of the case format (13 list ids, 6 fixture files), not planner mistakes. A resolver can only *remove* checks. Upstream work is the only kind that *adds* them, by matching lists by subset, reading an id from a list by a field, and adding fixture steps.
4. **Downstream judgement is where safety leaks.** Every option other than code gives some agent the power to void a criterion after seeing a failure. That is the thing the acceptance-immutability rule was written to prevent.

So the feature as specified, "resolve blocks automatically", is not the right answer. The right answer is: **stop generating the defective artifact, let code withdraw what slips through, attach proposed edits to the rest, and treat provider overload as a pause, not a block.**

## Ticket proposals

Ranked by what unblocks a real unattended run first. Each is 1.5–4 h. They take the next free ticket numbers when accepted; none is added here.

### A · Lists in an acceptance case match element by element

An expected `json` list matches a list of the same length whose items each match in turn, objects by the fields they name, so T11's case says what its item says. *Depends on: T70 · 2 h*

- `subset_mismatch` compares lists item by item when both are lists of the same length; a different length is reported as `expected N items, got M`.
- A list mismatch names the first index that differs and quotes that item, not the first 80 characters of the whole response.
- docs/gates.md's matching sentence and a new decision say that lists now match by subset, item by item, and why.

Done when:

- [ ] `[{status: Open} ×3]` matches three full demand rows that are each `Open`, and fails on two rows or on one `Resolved` row <!-- check: gate:test -->
- [ ] Every existing acceptance test passes unchanged, scalar lists still compare by equality, and `true` still never equals `1` <!-- check: gate:test -->
- [ ] A length mismatch reports both lengths, and an item mismatch reports its index <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

### B · A declined item never passes through the acceptance gate

An item the authoring pass declined goes to the reviewer even when it is marked `gate:acceptance`. *Depends on: T72 · 1.5 h*

- `gate_checked` leaves out an item whose number is among the case file's declined items. The run loop and `spool review` pass those numbers in.
- An item marked `gate:acceptance` that no case covers is reported once, as a plan problem in the drawer.

Done when:

- [ ] An item marked `gate:acceptance`, declined, with the remaining cases passing, reaches the reviewer and is not marked met by the gate <!-- check: gate:test -->
- [ ] An item marked `gate:acceptance` and covered by a passing case keeps the gate's answer <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

### G · A provider overload pauses the run; it doesn't block the ticket

An implementer or reviewer run that ends on a provider overload, after the backend's own retries, is paused and resumed like a usage limit, never counted. *Depends on: T71 · 3 h*

- The backends' parsers report an overload as a distinct outcome from a structured field: an HTTP status or error type in the stream, never matched from free text. A backend with no such field keeps today's behaviour, and the ticket file says which backends have one.
- `agent_stopped` treats it as `USAGE_LIMITED` is treated: an `interrupted` attempt and a `PAUSED` run with a resume time and capped backoff, bounded by `limits.max_usage_pause_h`.

Done when:

- [ ] A fake backend reporting an overload pauses the run, the attempt is `interrupted`, and the run resumes and finishes without spending a retry <!-- check: gate:test -->
- [ ] An overload lasting past `limits.max_usage_pause_h` blocks, naming the limit <!-- check: gate:test -->
- [ ] An `error` outcome with no overload signal still blocks as before <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

### C · A case today's authoring rules refuse is withdrawn before the run

A case on main that breaks a structural authoring rule is withdrawn by code for the run, its item goes to the reviewer, and the withdrawal shows in the drawer, the run's phase lines and the unattended summary. *Depends on: B · 3.5 h*

- One pure predicate in the gates package, `(case, ticket) → reason | None`, made of `check_answer`'s structural rules (ids the ticket doesn't fix, over-long lists, commands not allowed, `{{stepN.id}}` from a list route) plus, until A lands, an object inside an expected list. `check_answer` calls it too.
- `acceptance_gate` runs only the cases the predicate keeps and reports the rest as `withdrawn: <case>: <reason>`. An item whose every case is withdrawn is treated as declined.
- `prepare_cases` records an `acceptance.withdrawn` event and a phase line once per run. The merge's `integrate` event lists the withdrawn cases. The summary gets a "Decided while you were away" section.
- The case file is never rewritten.

Done when:

- [ ] T11's case file as committed, without A, withdraws case 1, runs case 2, and sends item 2 to the reviewer; no attempt is used <!-- check: gate:test -->
- [ ] A case file the user edited (not `written_by_spoolhq`) is treated the same way, and the event says the file was the user's <!-- check: gate:test -->
- [ ] A case that only failed at run time, with no structural rule broken, is never withdrawn <!-- check: gate:test -->
- [ ] The unattended summary lists each withdrawal with its ticket, case, rule and item <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

### E · A block carries the edit that would clear it, for a person to accept

A test-guard deletion refusal, and a lint failure in a project with no `format` command, attach an exact proposed edit to the blocked ticket. A person accepts it, which applies the edit and unblocks with a generated note; unattended runs only list it. *Depends on: C · 4 h*

- Proposals: the `allow_deletions` globs that cover the refused test files, taken from the test guard's own result, never from a log; and declaring `format` and `format_check` when the project has neither.
- `POST …/tickets/{id}/proposals/{n}/accept` applies the edit to the ticket file or `project.yaml` and calls the existing unblock. The proposal and its acceptance are events.
- The ticket drawer and Needs you show the proposal. The summary's "Waiting for you" lists it.

Done when:

- [ ] T07's recorded test-guard refusal yields a proposal adding `frontend/src/features/create-item/**` and `frontend/src/widgets/items-panel/**`, and accepting it unblocks the ticket <!-- check: gate:test -->
- [ ] In unattended mode no proposal is ever applied, and the ticket stays blocked <!-- check: gate:test -->
- [ ] An implementer attempt can't create or accept a proposal <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

### F · A case step can take an id from a list response by a field

`{{stepN[description=Bracket].id}}` reads the id of the one list item whose field matches, so the 13 items declined for list-only ids can have cases. *Depends on: A · 4 h*

- The selector matches exactly one item, or the case fails with how many matched. The authoring prompt and `check_answer` allow it where decision 603 refuses `{{stepN.id}}`.
- A new decision narrows 603.

Done when:

- [ ] A step selecting one item by a field fills that item's id; zero or two matches fail with the count <!-- check: gate:test -->
- [ ] `check_answer` accepts a selector on a list route and still refuses a bare `{{stepN.id}}` there <!-- check: gate:test -->
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows <!-- check: gate:test -->

**Not proposed:** a triage agent; an extended reviewer; letting the planner re-author cases during a run; resolving after a no-progress stop; any automatic change to a gate, a setting, the scope or an item. §2 and §3 give the reasons.

## What could not be determined

- Whether T11's implementation returned exactly three rows: the response is cut at 80 characters in both the gate output and `acceptance.log`.
- Whether T11 item 1's decline ("the declared seed-demands invocation is not an allowed command") is right. Decisions 599 and 602 say a declared command without a placeholder is allowed token for token. Confirming it means re-running the authoring pass.
- Whether any case file already on main breaks a rule added after it was written. C's first test would show it; it was not run here.
- Whether the `codex-cli` and `claude-code-cli` streams carry a structured overload signal. G depends on that, and says what happens without one.
- Rates. With 19 blocks, two projects without failure classes and one project on today's loop, the counts show which failure kinds occur, not how often.
