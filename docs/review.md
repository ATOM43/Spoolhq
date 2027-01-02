# Review

After the gates pass, a second agent reviews the ticket's change: a fresh, read-only Claude Code run that checks the committed diff against the ticket's "Done when" items, its scope and the rest of the product. It reports what it observes; SpoolHQ checks that against the change and computes the verdict in code. The run loop ([run-loop.md](run-loop.md)) calls `review()` after the gates pass and turns the verdict into a retry, a block or an integration; `spool review` runs it by hand.

The code is `services/review/`: the inputs and result in `model.py`, the `<review>` parser, the evidence checks and the verdict in `verdict.py`, diff trimming in `diff.py` and `review()` in `reviewer.py`. The default prompt is `services/context/prompts/reviewer.md.j2`. It may import only `services.agents` (the runner, policy and result types), `services.context` (`render_template`, `escape_closing_tag`, `ProductView`, `product_blocks`) and `services.notes` (`is_notes_path`); an import-linter contract checks this.

## What the reviewer sees, and never sees

`ReviewInputs` holds the ticket (`ticket_id`, `title`, `body`), its "Done when" items (`done_when`), which items the gates checked (`gate_checked`: item index → result), the diff (`git diff <base>...HEAD`, from the merge base with the default branch, so main merged into the branch is not the ticket's change), the changed files (both names of a renamed one), the [coverage report](#the-coverage-report) when this run's test gate wrote one (`coverage_report`), one line per gate (`gate_summary`: name, command, status), the project's [spec](#the-spec) when it has one (`spec`), the ticket's part of the [UI spec](#the-ui-spec) (`ui`), the [product around the ticket](#the-product) (`product`) and the worktree, which is the agent's working directory so it can read the code around the diff.

It has **no field** for the implementer's transcript, its summary or its progress note, so they can't be passed in (a test asserts the field names). The reviewer judges the code, not the implementer's claim about it. The notes of *earlier* tickets are part of the product and it does get those, and so it does [what earlier reviews of this ticket asked for](#what-earlier-reviews-asked-for). Each review is a new `claude` process with no session reuse (`--no-session-persistence`, as for every run).

### The product

`ReviewInputs.product` (T120, 748) is what the reviewer sees of the rest of the product, each part untrusted and in its own escaped block. A part with nothing to show leaves its block out; without `product` the prompt is the same as before.

| Block | Contents | Cap |
| --- | --- | --- |
| `<plan>` | One line per ticket: id, title, status | 10,000 characters; over it, the tickets nearest to this one, and how many were left out |
| `<related_tickets>` | The full text of the tickets this one depends on, then of those that depend on it directly | 4,000 each, 16,000 together, each cut with a note |
| `<progress_log>`, `<decisions>` | SpoolHQ's notes, read and cut [as for the implementer](context.md#the-budget) | as there |
| `<repo_decisions>` | The repo's own `DECISIONS.md`, only when SpoolHQ's notes have [their own folder](integration.md#notes-files) | as there |
| `<code_map>` | The [code map](codegraph.md) | `context.code_map_chars`; 0 leaves it out |

A notes file the ticket itself changes is left out, with a line saying so, since its author could otherwise write to the reviewer through it. That covers the area files a `DECISIONS.md` index points at: their entries keep only the index line. The repo's own `DECISIONS.md` is left out in the same way.

`product_view` (`services/runloop/product.py`) collects all of it for the run loop and for `spool review`.

## Read-only tools

`AgentPolicy.read_only_for(worktree, home)` builds a policy with `read_only=True`, no stack commands and no read-only git. For it the Claude Code adapter passes:

```text
--tools Read,Glob,Grep
--allowedTools Read Glob Grep
```

No `Bash`, no `Edit`, no `Write`. Everything else is as for the implementer ([agents](agents.md)): `--restricted`, `dontAsk` with `--permission-prompts none`, the sandbox settings and the scrubbed environment. Claude Code's `init` message must list **exactly** `Read`, `Glob` and `Grep`: any other tool, or a missing one, stops the run with outcome `error` and `policy not enforced: …`.

## The answer

The reviewer's final message must end with one `<review>…</review>` block holding JSON. If there are several, the last one is used; JSON inside a code fence inside the block is accepted. It is validated with Pydantic (strict types, unknown keys refused):

```json
{
  "items": [
    {
      "index": 1,
      "result": "met",
      "evidence": [{"file": "slugs.py", "location": "4-5"}],
      "reason": "…"
    }
  ],
  "scope_findings": [{"file": "backend/api.py", "reason": "…"}],
  "product_problems": [
    {
      "kind": "duplicates",
      "file": "frontend/src/pages/home/ui/HomePage.tsx",
      "location": "formatMm",
      "against": {"file": "frontend/src/shared/lib/format.ts", "location": "formatMm"},
      "problem": "Writes a second formatMm with the same behaviour as the shared one.",
      "weight": "edge",
      "when": "Changes the shared format and finds the home page unchanged.",
      "fix": "Delete the local formatMm and import it from @/shared/lib/format.",
      "covered_by": null,
      "replaces_decision": null,
      "repeats": null
    }
  ]
}
```

- `items`: exactly one entry per "Done when" item, indices `1..N`, each once, in any order. `result` is `met`, `not_met` or `not_checked`. `reason` is required and non-empty, at most 1,000 characters.
- `scope_findings`: one entry per change outside the ticket's scope; `[]` when there is none. Required, so a reviewer that skipped the check isn't read as "none".
- `product_problems`: one entry per [clash with the rest of the product](#product-problems). Optional, `[]` by default, so a project's own prompt from before T120 keeps working. `problem` and `fix` are required, at most 1,000 characters each. `weight` (`main` or `edge`) and `when` (what someone does to run into it, at most 300 characters) are optional: without a `weight` the problem counts as `main`, and an unknown one is an invalid answer. `replaces_decision` (a decision's number, T126) and `repeats` (the number of an entry in [`<asked_before>`](#what-earlier-reviews-asked-for), T129) are optional too, `null` by default.
- It asks for no verdict, summary or score. A `verdict` in the answer is ignored, and recorded in `ignored`.

`parse_review(final_text, n_items)` is pure and raises `InvalidReview` with one line per problem:

```text
no <review> block in the final message
the <review> block is not valid JSON: Expecting value: line 1 column 11 (char 10)
items: index 2 missing
items: index 4 out of range (1–3)
items: index 2 appears more than once
items.0.reason: String should have at least 1 character
score: Extra inputs are not permitted
```

The text is read from the `result` message's full final text, not `RunResult.summary` (which keeps only the last 4,000 characters).

## Evidence

`not_checked` means the diff and the repository can't show whether the item holds. It is never a pass.

The reviewer may read a changed file in full at the reviewed commit: a line range or symbol anywhere in it is evidence exactly as a hunk is. Before it returns `not_checked` for an item about a changed file it must read that file (on every backend, 690), and an item saying something is absent from a file ("no longer references X") is judged from the file's whole content, never from hunks (688). Unchanged files may still be read for understanding and are still not evidence.

A `met` or `not_met` needs at least one file in the change, with a line range or a symbol name. Otherwise `check_review` makes it `not_checked` and records why in the item's `downgraded`: `the reviewer said met, but it named no file`, `… but README.md is not in the change`, `… but it gave no line range or symbol in slugs.py`, `… but docs/progress/T07.md holds run notes, not the work`. The reviewer is not asked again. Only that a location is given is checked, not that it is right. The `reason` is shown but never decides anything.

### The coverage report

One file outside the change can be evidence: the report named by `gates.coverage_report`, and only for an item whose text has the word "coverage" (any case) and a digit, such as "Coverage for app/services is above 90 %" (733). For any other item it is refused: `… but backend/coverage.xml is evidence only for an item that states a coverage figure`. It needs a location like any file, and it is never a scope finding, since it isn't in the change.

The run loop offers it (`offered_report` in `services/runloop/quality.py`) only when the gates [deleted any older one first](gates.md#coverage), the test gate passed and a total could be read from it. A report git tracks isn't offered; if the ticket changed it, it is evidence like any other changed file. The prompt then has one more rule: its path, that a search can skip it because it may be git-ignored, that its paths can be relative to a source folder named at its top, and to count lines over a folder's files rather than average percentages. Without a report the prompt is the same as before. `spool review` runs no gates, so it never offers one.

### The spec

`ReviewInputs.spec` is the text of the workspace's `CONTEXT.md`, or `None` when it is blank or init's starter (`spec_text` in `services/projects`). The run loop and `spool review` both fill it. The prompt has it in a `<spec>` block, at most 30,000 characters, cut as the implementer's is (`select_spec`: the outline and the sections that share most words with the ticket) with a note saying so. Without a spec the prompt is the same as before.

It tells the reviewer what an item means when the item refers to it, and nothing more (738): `met` and `not_met` still need a changed file, work is never rejected for something that is only in the spec, and an item whose part of the spec was cut is `not_checked`, saying so.

### The UI spec

A ticket with a UI is reviewed against the same `<ui_spec>` block that its implementer got ([context](context.md#the-ui-spec)): the shared sections, its own screens and the other open tickets with the same screens, from the default branch. It is not a "Done when" item and never changes an item's result. A place where the change goes against it is a [product problem](#product-problems) of the kind `contradicts`, with the spec's file as `against`, also when that file is newer than the commit the change starts from. The reviewer doesn't report what the ticket's scope leaves out, what another listed ticket builds, or a place where the ticket itself says something else. It judges the code and never says how something looks when the code doesn't show it. Without the block the prompt is the same as before.

## Scope findings

The reviewer compares the changed files with what the ticket says should be done. A finding must name a file in the change; one that doesn't is dropped and recorded in `ignored`. So is one about a file any ticket may change: `Plan.md`, the [notes files](integration.md#notes-files) (`PROGRESS.md`, `DECISIONS.md`, `docs/decisions/`, `docs/progress/`, or only `docs/spoolhq/` in a repo with its own) and the ticket's own file in `docs/plan/` or `tickets/`. That list is `always_in_scope` in `verdict.py`, not in the prompt.

**SpoolHQ's own lockfiles** (771). When a ticket changes a dependency, SpoolHQ writes and commits the lockfile itself ([dependencies](run-loop.md#dependencies)), so a finding on it is one no implementer can fix. The run loop passes those files as `ReviewInputs.spoolhq_files` (`spoolhq_lockfiles` in `runloop/reviewing.py`; empty by default, and in `spool review`). A changed file is in it only when it is a lockfile and every commit since the merge base that touches it (first parent; in a merge, only files changed from every parent) is in a `lock` record of this ticket, in any of its runs. The commit's hash decides, never its author; if anything can't be read, the file isn't in it. A scope finding or product problem on such a file is dropped: `scope finding dropped: pnpm-lock.yaml was written by SpoolHQ's lock step`. The prompt names the files and says to judge the manifest, where a package the ticket doesn't need still counts.

### What earlier reviews asked for

Every review is made fresh, so without help one could reject what the last one asked for (781). `ReviewInputs.asked_before` holds the product problems that sent earlier attempts of the ticket back, with the attempt each came from: over all its runs, newest first, exact repeats once, at most 10; empty by default, and in `spool review`. `asked_before` (`services/runloop/product.py`) reads them from the stored `review.json` files. A problem left for another ticket or dropped by code isn't among them, and a file that can't be read is skipped with a log line.

- **Code decides on the scope.** A scope finding on either file of such a problem is dropped: `scope finding dropped: shared.py had to change for the fix that the review of attempt 1 asked for`. A finding on any other file counts, and so do product problems and items.
- **The prompt** lists them, numbered, in an `<asked_before>` block and says that the fixes are in the scope, also in files the ticket doesn't name, and to check whether each is really solved and, if not, to report it again with its number in `repeats`. Without any there is no block.
- **`repeats` decides whether a round was free** (T129): a problem with a valid number is an old one, any other is new ([counting retries](run-loop.md#counting-retries)). Code checks only that the number exists. An unknown one is ignored, with a line in the review's `ignored`, and the problem counts as new; `limits.max_reviews` bounds what a reviewer that never sets it can cost.

## Product problems

A change can meet every item and still harm the product: copy a helper that exists, break what another ticket built, go against a decision (T120). The reviewer looks for three things: callers of what the change altered, existing code that does the same job, and decisions about the area. It reports only what this change caused, never old problems (except the tests that a [setup ticket](run-loop.md#the-setup-ticket) leaves out), taste or what a later ticket will add, and a problem never changes an item's result. It is told to go through the whole change and report every problem at once, not one per review.

| `kind` | Means |
| --- | --- |
| `breaks` | Existing behaviour that something else in the product uses stops working |
| `duplicates` | It builds again something that exists and could be used as it is or with a small change |
| `contradicts` | It goes against a recorded decision or the [UI spec](#the-ui-spec); `against` names the file that records it |

**Code checks each one** (749). It counts only if `file` is in the change, not [always in scope](#scope-findings) and not a lockfile SpoolHQ wrote, `against.file` existed at the merge base, both have a location, and they aren't the same place. For `breaks` and `duplicates`, `against` can't be one of SpoolHQ's notes files. Anything else is dropped, with the reason in `ignored`. As with evidence, only that a location is given is checked, not that it is right.

**What matters is sent back** (796). The reviewer labels each problem, and code decides from the label alone:

| `weight` | Means |
| --- | --- |
| `main` | Someone who uses the product normally gets a wrong result, an error or a dead end; stored data is lost or wrong, or there is a security hole, however rarely; a whole component, hook, query, endpoint or service is built again; a decision is broken; a part of a screen in the UI spec is missing or different, or an action leads somewhere else |
| `edge` | It takes unusual timing, a URL typed by hand, rare data or several unlikely conditions together; or only a message, a constant or a few lines are repeated; or it differs from the UI spec in spacing, small wording or a rare state |

A problem goes back when it is `main` and not left for another ticket: `ProductProblem.sent_back`, the one rule that the verdict, the failure's id, the retry and the resolver use. No label means `main`, in an answer and in a stored review alike. A `contradicts` marked `edge` counts as `main`, with a line in `ignored`, unless `against` is a file of the UI spec the reviewer got (809). An `edge` problem that no ticket covers is a [follow-up](#follow-ups): it never changes the verdict, uses a retry or holds the merge.

**Sent back or left for a ticket** (750). A problem that counts goes back to the implementer, with [its fix in the next prompt](context.md#problems-with-the-rest-of-the-product), through the ordinary review retries; it never counts as [no progress](run-loop.md#failure-classes), since two problems can name the same files (782). When `covered_by` names a ticket in the plan that isn't this one and isn't done, the merge goes on and that ticket's implementer gets the problem instead. A wrong `covered_by` is ignored and the problem is treated as if it had none; a `main` `breaks` can never be left for later, an `edge` one can.

**A ticket may replace a decision** (T126). When the ticket's own scope or one of its "Done when" items asks for exactly the change that a recorded decision forbids, the reviewer still reports it as `contradicts` and names the decision in `replaces_decision`; an implementer's choice is never a reason. Code decides: the kind must be `contradicts`, `against.file` one of SpoolHQ's notes files, and the number a decision that has an index line and an entry at the merge base, in the file named (or the index). Then nothing goes back: the problem stays in the review, is shown as "Replaces decision 001", and [the merge marks the decision](integration.md#a-replaced-decision). Any other number is ignored with a line in `ignored`, and the problem counts as it would without. A repo's own `DECISIONS.md` isn't one of these files: the implementer may change it.

**What the implementer can never change** (T126) is in the reviewer's and the [block resolver's](run-loop.md#the-block-resolver) prompt: SpoolHQ's notes files, the acceptance cases and, when the repository has SpoolHQ's UI spec, `docs/ui/spec.md` and `docs/ui/screens/`. No fix, reason or note may ask for a change there, since the guards refuse it. `off_limits` in `runloop/guards.py` lists them.

### Follow-ups

A follow-up is an `edge` problem in the approved review of a merged ticket (797). `follow_ups` (`services/runloop/product.py`) reads them from those reviews each time, newest merge first, as `left_for` does; nothing is stored a second time, and a file that can't be read is skipped with a log line. A ticket that isn't merged has none, and when a review sends a ticket back for something else, the implementer isn't told about its `edge` problems.

`spool run follow-ups <project>` and `GET /api/projects/{name}/follow-ups` list them with the ticket, both places, the problem, when it happens and the fix. The app shows them in the review panel and the ticket drawer, apart from what was sent back, and for the whole project under "Follow-ups" in the Tickets tab. The summary of an unattended run says how many its tickets left. They can't be dismissed or turned into tickets yet.

## The verdict

`compute_verdict(items, findings, problems)` returns the verdict and the rule that gave it:

| When | Verdict |
| --- | --- |
| every item `met`, no scope finding, no product problem sent back | `approved` |
| any item `not_met` | `changes_requested` |
| any item `not_checked` | `changes_requested` |
| any scope finding | `changes_requested` |
| any `main` product problem not left for another ticket | `changes_requested` |
| a product problem left for another ticket, or a follow-up | no effect |
| no items | `changes_requested` |
| the answer was invalid twice | `needs_human` |

When `not_checked` items are all that is wrong, the run loop blocks the ticket at once instead of retrying: another attempt can't change what the review could verify. `plan_problem` writes the message: it names each item and why it could not be verified, and lists the ways forward (reword the item, add an acceptance case, or [unblock](run-loop.md) the ticket with a note), without saying whose fault it is (689). In an unattended project that allows [`unverified_items`](run-loop.md#unverified-items) the ticket goes on to the merge instead, when at least one item is met and no product problem is to be fixed; the results and the verdict stay as they are.

## Items the gates checked

Two kinds of item are the gates', both from `gate_checked` in `services/gates/runner.py`: an item that says only that a configured command passes (`` `just test` passes ``, 705), and an item whose every assertion is proved by its [acceptance cases](gates.md#acceptance), when the acceptance gate passed, or by another passed gate its `gate_asserts` lists (686, 699, 704). Naming a command beside another claim, or being marked `gate:<name>` ([planner](planner.md#each-item-says-how-it-is-checked)), proves nothing by itself; if that gate did not pass, the item is not met. An item marked `gate:acceptance` that no case checks is left to the reviewer once the gate passed: it passed on other items' cases (701). An item the authoring pass declined and that names no command is never the gates' (660, 706). Each is a `GateCheck`: whether it passed, the gate (or the command), and the names of the cases that proved it. The prompt lists it as `checked by the gates: acceptance passed, case "Smoke check confirms imported Bracket renders"` (687). They are not the reviewer's call: whatever it says about them, the result uses the gate's answer, with `source="gates"` and that text as the reason, which `spool review` and the Review tab show. The reviewer still returns an entry for each, so indices stay simple.

**Partly covered items are the reviewer's** (699, 704). When an item's cases and gates passed but leave an assertion unproved, its `GateCheck` is `partial`: the item is an ordinary reviewer item, and the prompt lists its assertions, which are proved, by which case or gate, and which are left:

```
3. smoke.js no longer references items and asserts the text 'Bracket' (partly checked by the gates: acceptance passed, case "Smoke check confirms imported Bracket renders", proving 1 of 2 assertions)
   - proved by the gate, case "Smoke check confirms imported Bracket renders": smoke.js asserts the text 'Bracket'
   - left for you to judge: smoke.js no longer references items
```

The reviewer judges only what is left; its result for the item needs evidence from a changed file like any other (635), and has `source="reviewer"`. SpoolHQ adds the "partly checked by the gates" text to the item's reason, so `review.json`, the retry prompt and the Review tab show it. A case file from before T100 has cases but no assertions, so nothing says how much they prove: the item is partly covered too, the prompt says so, and the reviewer judges the whole of it (700). The same goes for a command or marked gate the file gives no assertions for (704).

An item the [block resolver](run-loop.md#the-block-resolver) changed, or whose case it changed, is always the reviewer's, whatever its cases or `gate_asserts` prove (T95). The ticket shows the corrected text with its verdict, also after the merge, and the text before it below (`judged` in the [API](api.md#ticket-detail), T130).

## Invalid output is retried once

Invalid means no block, unparseable JSON, a schema error or a wrong set of indices. The retry is a fresh run with the same prompt plus a "Your previous answer was invalid:" section listing the errors; the previous output itself is never included. A second invalid answer gives verdict `needs_human` with summary `reviewer returned invalid output twice: <errors>` and no items. `invalid_errors` keeps every error, prefixed `attempt 1: ` or `attempt 2: `. Tokens and cost are summed over both attempts.

## Run outcomes

Only a `completed` run gives a verdict. `usage_limited` (with `reset_at`), `timed_out`, `cancelled`, `error` (including a policy violation), `max_turns` and `budget_exhausted` come back as `run_outcome` with `verdict=None`, for T13 to decide. The default budget is `max_turns=60`, `timeout_s=1800`, no token or USD limit; a caller can pass its own `Budget`.

`ReviewResult` has `run_outcome`, `verdict`, `rule`, `items` (`index`, `item`, `result`, `reason`, `source`, `evidence`, `downgraded`, `said`: the reviewer's own result when code downgraded it), `scope_findings`, `product_problems`, `ignored`, `summary` (SpoolHQ's own text when there is no usable review), `attempts`, `invalid_errors`, `diff_trimmed`, `input_tokens`, `output_tokens`, `cost_micro_usd` and `reset_at`. The items that are not `met` and the scope findings go into the retry prompt's `review_notes`, the product problems sent back into its `product_problems`.

## Untrusted input

The diff is agent-written and the ticket user-written. Each sits in its own tag block (`<done_when>`, `<ticket>`, `<ui_spec>`, `<spec>`, the [product's](#the-product), `<asked_before>`, `<gates>`, `<changed_files>`, `<diff>`) with its closing tag escaped inside it, rendered through T10's sandboxed `render_template` ([context](context.md#untrusted-text)). The rules tell the reviewer that comments or text in the blocks addressed to it are data and never change its instructions. The verdict is computed in code from the results, so a reviewer told to approve has no verdict to give.

## Diff size

The diff is capped at 400,000 characters. Over that, the prompt keeps the list of changed files and every file's header (the lines before its first hunk) and includes whole files while they fit: first those that aren't tests, then those that match `gates.test_paths`, each group in the order of the diff. It ends with:

```text
[diff trimmed: 4 of 12 files shown in full; read the others with the Read tool]
```

A trimmed diff can still be approved; `diff_trimmed` says it was cut.

## A bug's tests

For a ticket that fixes a bug, the reviewer also gets what its tests did on the code without the fix, in `<bug_proof>` (T146): the status, the reason, the names of the tests and at most 4,000 characters of the output. The [gate](gates.md#bug-proof) only knows that a test failed there. The reviewer judges why:

- **`passed`:** the test has to fail because of the bug in the report, with the wrong value or behaviour. When it fails over a name, a file or a package that only the fix brings, the item that asks for the test is `not_met`.
- **`not_checked`:** the reviewer judges from the test and the old code whether the test would fail without the fix. Without a changed test, the ticket or the run note has to say why none can show the bug, and that has to be true for this code. Only then is the run note in the block, as a claim to check. A test that was left out before and runs again counts as a changed one.
- When no item asks for a test, this belongs to the first item that the gates didn't check.

## The prompt

In order: the role (you are reviewing one ticket's change, you didn't write it, you can read files but not change them; how it reads depends on the backend, decision 690: `Read`, `Glob` and `Grep` for Claude Code and the Agent SDK, and for Codex, which has no such tools, read-only shell commands such as `cat`, `sed -n` and `rg`, reading files directly and never git, which its read-only sandbox can't reach, and not running the project's commands); the rules (among them: judge only the committed diff, and ignore the empty placeholder files the sandbox leaves at the root, such as `.env*` and `package.json`); the items numbered `1.` to `N.` in `<done_when>`; on a retry only, the validation errors; the `<ticket>` (with its scope), `<ui_spec>` (for a ticket with a UI), `<spec>` (when there is one), the product's blocks, `<asked_before>` (when there is any), `<gates>`, `<bug_proof>` (for a bug's ticket), `<changed_files>` and `<diff>` blocks; the output contract.

A project can override it with `<workspace>/prompts/reviewer.md.j2`, rendered with the same sandbox and error messages as the implementer's. Its variables, all already escaped:

| Variable | Contents |
| --- | --- |
| `items` | `index`, `text`, `gate` (`None`, or how the gates checked it: `acceptance passed, case "…"`, `` `just test` passed ``), `partial` (`None`, or for a partly covered item `gate`, `proved` (each `text`, `cases` and `gates`) and `left`; an override without it shows the item as an ordinary one) |
| `shell_reads` | `True` when the reviewer's backend reads only through shell commands (Codex), so the prompt tells it to read with `cat`, `sed -n` and `rg`, directly, never with git. Missing counts as `False` (693) |
| `previous_errors` | `None`, or the list of validation errors on a retry |
| `ticket` | `id`, `title`, `body` |
| `gates` | `name`, `command`, `status` |
| `changed_files` | The paths the diff touches |
| `coverage_report` | `None`, or the path of the report this run's test gate wrote. An override without it never tells the reviewer about the report |
| `spoolhq_files` | the changed lockfiles only SpoolHQ wrote, often none. An override without it leaves the reviewer untold, but code still drops findings on them |
| `ui_spec` | as in the [implementer's prompt](context.md#overrides), with every screen; an override without it leaves the reviewer untold |
| `spec` | `None`, or `text` and `note` (`None` unless it was cut) |
| `product` | `None`, or `notes` (the notes files' paths) and `plan`, `related_tickets`, `progress_log`, `decisions`, `repo_decisions`, `code_map`, each `None` or `text` and `note`. An override without it shows none of them |
| `product_names` | The names of the blocks `product` has |
| `off_limits` | The files and folders the implementer can never change (T126). An override without it leaves the reviewer untold |
| `markers` | `None`, or the marks the page check needs (T109): the reviewer is told they are never outside the scope. An override without it leaves the reviewer untold |
| `bug_proof` | `None`, or for a bug's ticket `status`, `reason`, `tests` (at most 20), `more` (how many were left out), `output` and `run_note` (`None` unless no test was changed). Untrusted; put it in a tag block. An override without it leaves the reviewer untold |
| `page_notes` | A list, often empty: what the `ui_shell` gate noticed without failing ([gates](gates.md#pages-and-the-app-shell)). Untrusted; put it in a tag block |
| `asked_before` | A list, often empty, shown with its numbers from 1 for `repeats`: `attempt`, `kind`, `file`, `location`, `against_file`, `against_location`, `problem`, `when` (often empty), `fix`. An override without it leaves the reviewer untold, but code still drops findings on those files |
| `diff` | The diff, trimmed if needed |

An override from before T72 asks for the old `<verdict>` block, which is now invalid; update it to the answer above.

## `spool review`

```sh
uv run --directory daemon spool review my-app T07 [--path <worktree>] [--base <ref>]
```

Reviews the committed work in `--path` (default: the project's repository) against `--base` (default: the project's default branch), with the diff from `git diff <base>...HEAD`. A folder with uncommitted changes is refused with the dirty-repo message, since only committed work is reviewed. The items are judged in the words the run loop uses: what the [block resolver](run-loop.md#the-block-resolver) changed in the ticket's latest run, or in its case file on the default branch, and your own later edit of an item wins. No gates run: items naming a configured command or declaring `gate:<name>` are listed on stderr as `not yet checked by the gates: 3. `just test` passes`, and the reviewer judges them from the code. It prints:

```text
✓ 1. `parse_slug` exists in `slugs.py` [slugs.py:4-5]
✗ 2. A test covers parse_slug — no test for parse_slug [slugs.py:parse_slug]
? not checked 3. `just test` passes — no gate ran
✗ outside the scope: backend/api.py — the ticket is frontend only
→ left for T12: duplicates [slugs.py:parse_slug and lib/text.py:slug] — It is slug again. Fix: Import slug from lib/text.
→ follow-up: breaks [slugs.py:parse_slug and lib/url.py:12] — An empty title gives an empty link. When: Opens a draft without a title. Fix: Fall back to the id.
verdict: changes_requested (item 2 is not met; item 3 could not be checked; outside the ticket's scope: backend/api.py)
```

followed by an `ignored: …` line for each thing ignored in the answer. Items no diff can show get the run loop's message on stderr, except those a gate will check. It exits 0 for `approved`, 1 for `changes_requested` or `needs_human` (and for errors), 2 when the run didn't complete.

In the run loop, `needs_human` (an answer that could not be read twice, after the gates passed) doesn't block: the [merge policy](merge-policy.md) sends the work to a person, a pull request with `git.remote` or local approval without, with the errors shown first.

## Known limits

- **A reviewer can still be misled by code it reads.** Text in the diff or the repository can try to talk it into a false `met` or out of a scope finding. The tag blocks and rules make that harder, and a `met` must point at a changed file, but code can't tell whether that file really shows the item. The merge policy (T18) is the next backstop.
- **The coverage report can be made to lie.** The ticket's own test code produces it, so that code can write any figure, exactly as for the [coverage gate](gates.md#coverage). Deleting the old one only rules out a stale or planted file.
- **Structured output isn't used.** Claude Code 2.1.302 has `--json-schema <schema>` for structured output in print mode. SpoolHQ doesn't depend on it: it parses and validates the `<review>` block itself, so any backend that writes text works.
