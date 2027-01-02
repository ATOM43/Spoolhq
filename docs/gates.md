# Gates

A ticket's work must pass the project's own `install`, `lint` and `test` commands (`commands` in [`project.yaml`](project-yaml.md)) before it merges. The gates run those commands in the ticket's worktree and return structured results: a status per gate, the exit code, a trimmed excerpt of the output that keeps the first failure, and the names of the failing tests. The run loop ([run-loop.md](run-loop.md)) stores the full output in the attempt folder and feeds failures into the retry prompt ([context](context.md)); `spool gates run` runs them by hand.

The code is `services/gates/`: the results in `model.py`, command splitting and the environment in `command.py`, running one process in `process.py`, the output rules in `output.py` and `run_gates` / `check_done_when` in `runner.py`. It imports no other service package (an import-linter contract checks this); callers pass the worktree path, the commands and the timeouts in as plain values.

## What runs

`run_gates(worktree, commands, timeouts, log_dir)` runs **install → [format](#format) → lint → test → [smoke](#smoke)** in `worktree`:

- If install fails, times out or can't start, format, lint, test and smoke are `skipped`.
- Lint and test both run even if lint fails, so one retry sees every error.

Each gate gets a `GateResult`: `name`, `command`, `status`, `exit_code`, `duration_s`, `excerpt`, `failing_tests`, `output_lines`, `output_truncated` and `log_path` (`<log_dir>/<gate>.log`, or `None` if the command never ran).

| Status | Meaning |
| --- | --- |
| `passed` | Exit code 0. |
| `failed` | Any other exit code. |
| `timed_out` | The timeout passed; `exit_code` is `None`. |
| `skipped` | Install didn't pass, the command isn't set (format: no command it may run, with the reason as its excerpt), or (smoke) the gate is turned off. |
| `error` | The program wasn't found or couldn't start; `excerpt` holds the message. |
| `not_checked` | Smoke: the project declares no smoke command. Acceptance: the ticket has no cases. Bug proof: nothing to run, or the result says nothing. Not a pass. |

`GateRun` holds the results (in a run, the five plus [acceptance](#acceptance) and the built-in [file size](#file-size), [test guard](#test-guard) and [secret scan](#secret-scan), and for a bug's ticket the [bug proof](#bug-proof)), `passed` (none failed, timed out or errored; `skipped` and `not_checked` don't fail a run), `first_failure` (the first gate that failed, timed out or errored) and `failed_commands` (every gate that didn't pass, in run order, comma separated: the block reason's detail). `to_gate_failures()` returns the failed and timed-out gates as plain dicts with the fields of T10's `GateFailure` (`command`, `exit_code`, `timed_out`, `output_excerpt`). Two runs on the same worktree give equal results apart from `duration_s`.

## Format

The `format` gate runs right after install and **before lint**, because an attempt's [failure class](run-loop.md#failure-classes) is its first failing gate's: formatting must fail as `format` before lint reports the same files. Its exit code decides; no gate's output is read to classify a failure (decisions 627–628).

| The project declares | The gate | Outcome |
| --- | --- | --- |
| `commands.format_check` | runs it | `passed` on exit 0, `failed` otherwise |
| only `commands.format`, in the run loop | runs it, then compares `git status` before and after | `failed` if the worktree changed (the excerpt lists the files), else `passed`. The change stays in the worktree: it is the attempt's one formatting repair, committed without running the formatter again |
| only `commands.format`, anywhere else (`spool gates run`) | doesn't run, because it would rewrite your files | `skipped`, the excerpt saying `commands.format_check` is needed to check formatting without changing files |
| neither | doesn't run | `skipped`, excerpt `skipped: project.yaml declares neither commands.format_check nor commands.format`. Never `passed` or `not_checked` |

Either command must equal a declared command token for token (`exact_command` in `command.py`; never a prefix, substring or first token) and runs like any gate, with lint's timeout. The gates package doesn't call git: only the run loop passes `status` (`status_entries`), and that is what lets the `format`-only gate run there (decision 631); if git then fails, the gate is an `error`.

## Smoke

Every other gate checks the code. The `smoke` gate checks the product: it runs the project's own `commands.smoke`, which starts the app and asks whether it works. **SpoolHQ holds no knowledge of any stack**: no browser, no HTTP client, no frontend detection. It runs a command and reads its exit code. The command is the template's, not SpoolHQ's: the template declares it ([templates](templates.md#the-contract-spoolhq-templateyaml)), a generated project's `project.yaml` copies it, and what it checks and how it cleans up is the template's business. `fastapi-react`'s is [`just smoke`](templates.md#its-smoke-recipe).

It runs right after `test` and before the built-in gates, in the worktree, without a shell, like the others, and gives the same `GateResult`, its excerpt trimmed to the same budgets. Its four outcomes, and only one is a pass:

| Outcome | When |
| --- | --- |
| `passed` | The command exited 0. |
| `failed` | It exited non-zero, or ran past `gates.smoke.timeout_s`. A timeout is a failure, not an absence: the excerpt starts ``gate 'smoke': `<command>` timed out after its <n> s limit``. |
| `skipped` | A command is declared but `gates.smoke.enabled` is `false`; it never runs. |
| `not_checked` | No `commands.smoke` is declared. |

`skipped` and `not_checked` don't fail the attempt or block the merge: the attempt goes on to review as before. Both are stored in the attempt's `gates.json`, so a later merge-policy rule can act on them. The Run tab's Gates panel shows `not_checked` as its own row state, "Not checked" with a question-mark icon, opened to show the reason (T96).

The command gets its own new, empty [data directory](#a-fresh-data-directory-per-run) in `SPOOLHQ_DATA_DIR`; its log ends with a line naming it, and a failed run's excerpt starts with that line.

The command runs in its own process group (on Windows a Job Object), stopped as a whole on a timeout or cancel, and anything it leaves there is stopped when it exits, so no server it started outlives the gate ([timeouts](#timeouts)).

Settings in [`project.yaml`](project-yaml.md):

```yaml
commands:
  format: just format   # optional; the format gate's fallback and the repair
  format_check: just format-check   # optional; the format gate runs it
  smoke: just smoke     # optional; the smoke gate runs it
  start: just start     # optional; starts the app without reload and keeps running
gates:
  smoke:
    enabled: true       # default
    timeout_s: 300      # default; 1-7,200
    ui_report: false    # default; true: the command reports on the UI's pages
```

`start` is a declared command no gate runs; the [template contract check](templates.md#the-contract-check) checks it with `format` and `format_check`, and the implementer is offered `format`, `format_check` and `smoke` but never `start`, which doesn't exit.

### Pages and the app shell

Every ticket is built in a fresh session, so a page can come out without the shared header and navigation, or with its own copy of them, while every other gate passes. In a project with a [UI spec](ui-spec.md), the smoke command is therefore asked to open the pages that have to be there and to report what it found; the built-in gate `ui_shell` ("App shell" in the app) judges the report (T109). SpoolHQ still knows no browser and no stack: the gate starts nothing, and any smoke command in any language can write the report.

**Two attributes** mark a page: `data-shell` on the one root element of the app shell, around the header, the navigation and the page's content, and `data-screen="<id>"` on the root element of each screen's content, with the screen's id from the UI spec.

**Which pages are due** is decided by code (`due_ui` in `services/runloop/pages.py`) from the spec committed on the default branch and the tickets. Screens with `route: none` are left out.

| | When |
| --- | --- |
| a screen is *complete* | its status is `existing`, or at least one ticket names it and all that name it are done or the current one |
| a screen is *started* | a done ticket or the current one names it, and others are still open |
| the shell is *due* | its status is `existing` or `changed`, or the ticket with `ui_shell: true` is done or the current one |

Any other screen isn't due and is never sent.

**What the smoke command gets.** With at least one page due, two more environment variables, both paths in the run's own [data directory](#a-fresh-data-directory-per-run). Otherwise both are missing. The directory is new for every run, so an older report never counts.

`SPOOLHQ_UI_PAGES` names a JSON file that says which pages to open:

```json
{"version": 1, "pages": [{"screen": "books", "route": "/books"}]}
```

`SPOOLHQ_UI_REPORT` names the file to write, with exactly one entry for each page asked for:

```json
{"version": 1, "pages": [
  {"screen": "books", "url": "/books", "opened": true, "reason": "",
   "shells": 1, "screens": ["books"], "links": ["Books", "Add book"]},
  {"screen": "book", "url": "/books/:id", "opened": false, "reason": "no path for ':id'"}
]}
```

- `shells`: how many visible elements have `data-shell`.
- `screens`: the `data-screen` of every visible element inside the shell.
- `links`: the texts of the visible links inside the shell but outside the screen's element, in order.
- A page that couldn't be opened has `opened: false` and a `reason`; the other three fields may be left out. Go on with the next page.
- A route may have a `:parameter`; the command puts in a value from the data it seeded, or reports the page as not opened.

The command's exit code stays its own: 0 when the app works, whatever the report says.

**The report is untrusted.** It has to be a regular file (no link) of at most 1 MB with at most 60 pages, only the fields above, and no page twice, missing or not asked for; else it is unusable, with the reason. Texts are cut to one printable line, and secrets are removed.

| Result | When |
| --- | --- |
| `failed` | a complete screen without a `:parameter` in its route wasn't opened, or a complete screen's marker is missing; or an opened page has no shell although it is due, or more than one |
| `passed` | none of that, and at least one page was judged |
| `not_checked` | there is no UI spec, no due page, no smoke command or no report; smoke is off, failed or timed out; or the app had its shell before the plan and no page has `data-shell` yet |

The message names each page and what to add: `/books (screen 'books') has no element with data-shell: render it inside the app shell`. While the shell isn't due, a page without one can't be judged, since `screens` lists only what is inside a shell; it is left out and never fails.

**Notes** never fail: a started screen without its marker, a page with a `:parameter` (or a started one) that wasn't opened, and links that differ from those of more than half of the opened pages, with both lists. They are in the gate's output as `note: …` lines, and the reviewer gets them as [data](review.md#the-prompt).

`not_checked` doesn't block a merge, as for smoke. A failure goes back to the implementer like any other, with its retries, the comparison for "no progress" (the problems count, not the notes) and the block resolver.

`gates.smoke.ui_report: true` in `project.yaml` says that the smoke command writes the report. A passed smoke without a usable report then fails `ui_shell`, so nobody drops the check by accident. A [template](templates.md#the-contract-spoolhq-templateyaml) declares it with `ui_report`.

## Acceptance

The `acceptance` gate judges a ticket by its own "Done when" items, as tests the implementer did not write and cannot change (T70). It is its own row, after `smoke` and before the built-in gates, so "the ticket's criteria fail" reads differently from "the suite regressed".

**The cases.** One YAML file per ticket, `<gates.acceptance_dir>/<ticket>.yaml` (default `tests/acceptance/`, a template can set it with `acceptance_dir`). A case is exactly one of two kinds; there is no third, no expression language and no condition:

```yaml
ticket: T03
items:                            # what each "Done when" item claims, one thing per line
- item: 1
  assertions: [it identifies rev1, it identifies rev2]
- item: 2
  assertions: [the CLI lists rev1's mass, the CLI no longer reads masses.json]
- item: 3
  assertions: [an updated demand is returned]
- item: 5
  assertions: [the suite passes, the export has a header row]
  gate_asserts: {test: [1]}       # optional: what another gate's passing proves; 2 is left
cases:
- name: compare identifies both revisions
  item: 1                         # the "Done when" item it checks
  asserts: [1, 2]                 # the assertions of that item it proves, counted from 1
  http:
    method: GET
    path: /api/compare?a=rev1&b=rev2
    body: null                    # optional, sent as JSON
    status: 200
    json: {a: {revision: rev1}}   # optional subset: named fields must match, others ignored
- name: the CLI lists rev1's mass
  item: 2
  asserts: [1]                    # partial: assertion 2 is left to the reviewer
  command:
    argv: [uv, run, sim, list]    # no shell
    exit_code: 0
    stdout: "rev1  2.5 kg"        # a substring stdout must contain
- name: an updated demand is returned
  item: 3
  asserts: [1]
  http:
    before:                       # optional: requests that create the state first
      - {method: POST, path: /api/demands, body: {load_n: 120}}
    method: PUT                   # the expectations apply to this, the last request
    path: "/api/demands/{{step1.id}}"
    body: {load_n: 150}
    status: 200
    json: {load_n: 150}
declined:                         # items no case can check, and why
  - item: 4
    reason: it asks for a README section
```

**Assertions** (698, 699). `items` breaks a "Done when" item into its assertions, each one thing the item claims, together saying what the item says and nothing more; each case's `asserts` names the ones it proves. The authoring pass writes both, and code only counts: an item is checked by the gate alone when its cases' `asserts` together name every assertion, else it goes to the [reviewer](review.md#items-the-gates-checked) with what is proved and what is left. No code reads an assertion's or a case's text to judge cover. An index out of range, one named twice, an empty `asserts`, or a missing one where the item has assertions makes the file invalid, naming the case; if you add a case by hand, give it `asserts`. A file from before T100 has no `items` and no `asserts`; it stays valid, is never rewritten for this, and its items count as partly covered (700).

**What another gate proves** (703, 704). An item that names a project command beside other claims, or is marked `gate:<name>`, gets `gate_asserts`: gate name to the assertions that gate's passing result proves. Cover is one union of the cases' `asserts` and the `gate_asserts` of every gate that passed. A gate that isn't listed proves nothing: the item goes to the reviewer with the gate's result named, which is what happens to every file from before this. The same index errors make the file invalid, naming the item and the gate, and `acceptance` can't be a key. An item that says only `` `just test` passes `` needs no entry and takes the command's result (705).

An `http` case may list up to 10 `before` requests, run in order; each must only not fail (no connection error, status below 400), and the `status` and `json` expectations apply to the last request. A later request's `path`, `body` or `json` may use `{{stepN.id}}`, the `id` field of step N's JSON response (`before` counts from 1); only an earlier step may be named, and a step whose response has no `id` fails the case. It reads the same quoted or not.

A `before` step whose response is a list may pick one element with a `select` block and bind one of its fields (decision 669):

```yaml
before:
  - method: GET
    path: /api/components
    select: {where: {name: Bracket}, field: id, as: bracket_id}
method: PATCH
path: "/api/components/{{bracket_id}}"
body: {threshold_mm: 15.0}
```

`where` is a flat map of field to literal value; an element matches when each field is present with exactly that value and type (the `json` rule below). **Exactly one** element must match: zero or several fail the case, naming the count and the `where`, never taking the first. `field` must be present and a string, number or boolean. `as` is `[a-z][a-z0-9_]*`, once per case and never `stepN`. A later step's `path` or `body` uses it as `{{name}}`: in a body only as a whole value, which keeps its JSON type; in a path percent-encoded as one segment, so `/`, `?` or `#` in the value can't change the route. A value with a control character is refused. It never reaches `json`, `method` or a command's `argv`. A bare `{{stepN.id}}` on a route the ticket declares returns a list is refused at authoring with a pointer to `select` (670). There are no other variables, filters or conditions: a criterion that needs more is declined.

In a `json` expectation, one rule applies at every depth (decision 664): a list matches a list of the same length, item by item in order; an object matches when every key it names is present and matches, and other keys are ignored; a scalar or `null` must be equal and of the same type, so `1` matches neither `"1"`, `1.0` nor `true`, and an expected `null` needs the key present. So `[{status: Open}, {status: Open}, {status: Open}]` passes for three full rows that are each `Open` and fails for two or four. A mismatch names the path to the first difference and both values (`$[1].status: expected "Open", got "Resolved"`, `$: expected 3 items, got 2: [...]`); a quoted value over 400 characters is cut and marked `… (truncated, N characters)`. The file is parsed with ruamel's safe loader and validated (`services/gates/cases.py`); nothing in it is evaluated.

**Items the resolver changed** (T95). `resolved` lists items whose text or cases the [block resolver](run-loop.md#the-block-resolver) changed, with the ticket's text (`was`) and the text judged instead (`text`). SpoolHQ writes it; no gate decides those items again.

**Written at plan approval.** Approving a plan starts a background `plan` run in which the planner's backend, read-only, writes the cases of every approved ticket the planner generated (it has a `needs_examples` key, as for [`unanchored_criteria`](planner.md)), one at a time, with the ticket, the spec and the evidence inventory (`services/planner/acceptance.py`); the approval request returns at once. When the ticket has an `## Interface` section ([ticket format](ticket-format.md#interface)), the prompt tells the pass to assert the routes and commands it declares, though the repository doesn't have them yet, rather than invent a path or decline. It answers with each item's assertions, the cases, and under `declined` each item no case can check, with why. Code checks the answer: every item with a case has its assertions; `gate_asserts` names only gates the project declares; `http` cases only when there is a `start` command; each command case's `argv` starts with one of the commands the implementer may run, or equals token for token a command the ticket's `## Interface` declares with no placeholder (the gate allows the same; never a prefix, since `uv run <script>` would allow `uv run` and so any program); no case writes an integer id (a number-only path segment or query value, or an `id`/`*_id` field) the ticket doesn't fix in a path (`/api/x/15`) or right after the word `id`, since the app assigns those (a `select`'s `where` included): take it from an earlier step or decline; no expected `json` list is longer than three items unless the ticket states its length, since the evidence shows only excerpts of lists; and no expected `json` holds an empty object `{}` at any depth, which matches any object (731; an empty list `[]` is fine). A case that reads `{{stepN.id}}` from a step whose declared route returns a list (`→ 200 [...]`) is an invalid answer whose message points at `select` (670). A case that runs a command the interface declares only with a placeholder is dropped and its item declined with why. The pass is also told the sample data's folder and file names, to fetch or create records by. An item neither covered nor declined is declined as "the authoring pass wrote no case for it". An invalid answer is retried once. In the second answer a case one of these rules refuses is left out instead, and its item declined with that reason unless another case or a `gate_asserts` is left for it; any other problem still fails the answer (732). SpoolHQ commits each file to the default branch as `spool: <ticket> acceptance cases`, from a throwaway worktree, so the drawer's Acceptance cases section and the ticket list's case count show them from then on, and you can read and edit them before anything runs. The plan run's phase lines say what happened per ticket.

The file SpoolHQ writes ends its header with `# spoolhq-sha256: <hash>`, the hash of the rest. Approving a plan again re-writes a ticket's file only while it still matches that hash; a file you edited is kept, as a re-plan keeps a ticket you edited.

**Before the worktree.** When a generated ticket starts and its file isn't on the default branch (approval's pass failed, or hasn't reached it yet), the run's worker writes it the same way before creating the worktree, so the cases are always in its base. With `git.remote` it fetches first, since the file may be on GitHub already, and [pushes the commit](github.md#spoolhqs-own-commits). A run and approval's pass never write the same ticket at once: the second waits and finds the file.

**Declined items run anyway.** A ticket whose items are all declined runs; its acceptance gate reports `not_checked`, its command reads `acceptance cases: 0 items with cases, N declined and left to the reviewer`, and it lists each declined item and its reason, and lint, the tests and the reviewer cover it. A ticket with some cases runs them, and the gate's output still lists the declined items: its command reads `acceptance cases: N items with cases, M declined and left to the reviewer` and its excerpt ends with one `left to the reviewer: Done when item N: <reason>` line each, passed or failed. A declined item is not the gate's: it reaches the reviewer as an ordinary item, even when marked `gate:acceptance`, and is never counted as a pass (660). An item whose cases prove all its assertions, when the gate passed, reaches the reviewer as checked by the gates, naming the gate and its cases, with or without a `check:` marker ([review](review.md#items-the-gates-checked), 686). The drawer lists them too. Only a pass that fails (the backend errs, or the answer never parses) or an invalid file on the default branch holds the ticket in `awaiting_approval` with the reason. Fix the cause or write the file yourself and commit it, then approve: the ticket goes back to `ready` and the next run tries again. A ticket with `unanchored_criteria`, and a hand-written one, gets no pass.

**Withdrawn cases** (T94, 729–730). The rules on a case (`services/planner/case_rules.py`) are also applied to the file on the default branch, which may be older than a rule or edited by hand. A refused case is withdrawn for the run: it doesn't run and uses no attempt, and the file is never changed. What is withdrawn depends on who wrote the file:

| Rule the case breaks | File as SpoolHQ wrote it | File a person edited |
| --- | --- | --- |
| an `http` case, and the project has no start command | withdrawn | withdrawn |
| a command that is neither the implementer's nor declared exactly | withdrawn | withdrawn |
| `{{stepN.id}}` read from a route declared to return a list | withdrawn | withdrawn |
| an integer id the ticket doesn't fix | withdrawn | runs |
| an expected list over three items whose length the ticket doesn't state | withdrawn | runs |
| `{}` in the expected `json` | withdrawn | runs |

A case that only fails is never withdrawn. A withdrawn case proves nothing: an item left with neither a case nor a `gate_asserts` goes to the reviewer like a declined one, and an item with another case is partly covered. The gate's excerpt has a line `withdrawn: <case>: <reason>` for each, its command ends with `, N cases withdrawn`, and with no case left the gate is `not_checked`. The implementer's prompt, the drawer, the [run log](runs.md#events), `spool runs show` and the [unattended summary](run-loop.md#unattended-mode) name them too. Fix the case in the file to bring it back.

**Immutable to the implementer.** Any change the branch makes under `gates.acceptance_dir` since its merge base with the default branch (a deleted or emptied file, a changed status, a dropped field, a shorter `stdout`, an added file) fails the policy step with "The agent changed its acceptance cases: <file>" and goes back as a retry, like the notes files. The implementer's prompt says where its cases are and that it must make them pass without editing them.

**Running them.** Command cases run in the worktree without a shell. For `http` cases the runner binds a free ephemeral port, starts `gates.acceptance.start` (else `commands.start`) with that port as its last argument, waits up to 60 s for a connection, runs the cases against `http://127.0.0.1:<port>`, then stops everything it started and checks nothing listens on the port any more (a held port fails the gate). It never reads a configured URL and never uses port 8000. The app and everything it started are stopped like any other command ([timeouts](#timeouts)).

**Every case starts clean** (T177, decision 1092). No case sees what another one did, whatever their order:

- An HTTP case gets a newly started app, on its own port, with a new, empty [data directory](#a-fresh-data-directory-per-run). Cases that only send `GET`, `HEAD` or `OPTIONS` share one app. Any other request uses it up, whatever it was answered, so the next case gets a new one.
- Each command case gets a new, empty data directory.
- An app is stopped, its port checked and its directory removed before the next one starts.
- When the app can't start, or keeps its port, the gate fails and the app isn't started again. The cases left say `not run: …` with the reason.
- `gates.acceptance.timeout_s` is one limit for all cases and all starts. When it runs out, the message also says what the starts took: `gate 'acceptance' timed out after its 300 s limit; the app was started 40 times, which took 290.2 s`. Then make the start quicker, or raise the limit.
- The output of every start is in `acceptance-start.log`, each after a line `--- app started for case: <name>`.

The prompts of the writer of the cases and of the [block resolver](run-loop.md#the-block-resolver) say so. **Case files from before T177 aren't rewritten.** A file whose cases rely on each other now fails: the resolver repairs it, or you do, by giving each case its own `before` steps.

| Outcome | When |
| --- | --- |
| `passed` | Every case passed. |
| `failed` | A case failed (the excerpt names each, with its item), the app never answered, the gate ran past `gates.acceptance.timeout_s`, or a port stayed held. |
| `skipped` | Install or smoke failed: the app can't be judged by its criteria then. |
| `error` | The ticket's file in the worktree is invalid. |
| `not_checked` | The ticket has no cases (the excerpt lists each declined item and why), or all its cases were [withdrawn](#acceptance), or carries `unanchored_criteria`, or the app [ignored `SPOOLHQ_DATA_DIR`](#a-fresh-data-directory-per-run). Never a pass. |

```yaml
gates:
  acceptance_dir: tests/acceptance   # default
  acceptance:
    start: just start                # optional override of commands.start, for a repo with no template
    timeout_s: 300                   # default; 1-7,200
```

## File size

After install, lint and test, the run loop adds a built-in fourth gate, `file_size` ("File size" in the app's Gates panel), so a size limit holds in every project, including existing repos without a line check of their own. It is code, not a command: `check_file_sizes` in `services/gates/size.py`, given each file the ticket added, changed or renamed with its content before the ticket (the run loop's `changed_files` in `services/runloop/guards.py` reads them with git, since the gates package imports no other service). "Before" is the merge base with the default branch, so a merge of main into the ticket's branch never counts as the ticket's change.

- The limit is `gates.max_file_lines` in [`project.yaml`](project-yaml.md) (default 500; `0` turns it off and the row shows `skipped`).
- Lines are counted like SpoolHQ's own `scripts/check_line_limit.py`: `len(text.splitlines())` of the file read as UTF-8.
- A file at most at the limit passes. A longer one fails, unless it was already longer before the ticket and didn't grow: shrinking or keeping its length is fine.
- Skipped: files with a NUL byte (binary), symlinks, deleted files and anything matching `gates.max_file_lines_exempt` (default `**/*.lock`, `**/*-lock.*`, `**/*.min.*`).
- Skipped too, whatever that setting says: every file that the implementer may never change (T177, decision 1093), since it couldn't shorten one. These are SpoolHQ's notes files, `gates.acceptance_dir`, `.spoolhq/` and SpoolHQ's [UI spec](ui-spec.md#the-committed-files): the list the reviewer and the resolver [are given](review.md), as of the commit that the branch starts from. The secret scan and the test guard still look at them.

Its command reads `max 500 lines per file`, and a failure lists every file, one per line:

```text
src/big.py: 612 lines, over the 500-line limit
src/old.py grew from 640 to 655 lines; it was already over the limit
```

A failure goes back to the implementer like any gate failure ("The built-in gate (max 500 lines per file) failed:" and the list in the retry prompt). A template's own line check (the `fastapi-react` justfile's `check_line_limit.py`) stays and runs as part of `lint`. `spool gates run` and the template contract check run only the three commands: the built-in gates need a ticket's diff.

## Test guard

The fifth gate, `test_guard` ("Test guard" in the app), keeps a ticket from making its tests pass by having fewer of them. It is code (`check_tests` in `services/gates/testguard.py`), given the ticket's changes against the same merge base as the file-size gate (`ticket_changes` in `services/runloop/guards.py`: every added, changed, renamed and deleted file with its content before the ticket and its added lines from `git diff -U0`). It looks only at test files: those matching `gates.test_paths` (default `**/tests/**`, `**/test_*.py`, `**/*_test.py`, `**/*.test.*`, `**/*.spec.*`), and every `.rs` file with tests, since Rust's unit tests live next to the code. It fails when the ticket:

- deletes a test file;
- removes tests from a test file it keeps, or adds a skip or focus marker to one (below);
- fails the coverage check (below).

**Python test files** that parse before and after are read with the standard library's `ast`, never run:

- The guard counts functions whose name starts with `test_` (`def` and `async def`, at module level and inside classes, nested classes too; not functions nested in other functions). Fewer after than before fails. Counting rather than comparing names means renaming a test passes: that is refactoring, deleting is not.
- It counts skip markers: `pytest.mark.skip`, `pytest.mark.skipif`, `pytest.mark.xfail`, `pytest.skip(…)` (so a module-level one, as an attribute anywhere in the file), `unittest.skip`, `skipIf`, `skipUnless` and `expectedFailure`, matched by the last two parts of the dotted name so `from pytest import mark` / `@mark.skip` and `pytestmark = mark.skip` count, plus `skip`, `skipIf`, `skipUnless`, `expectedFailure` and `xfail` used bare as decorators. A label found more often after than before fails, reported at its added lines. A marker already in the base, also one that moved with its test, passes. A renamed import (`import pytest as pt`) isn't followed.

**Rust** is read from its text by `services/gates/rust_source.py`, never compiled or run:

- A test is a function with `#[test]` or an attribute whose path ends in `::test` (`#[tokio::test]`); other attributes and comments may stand between it and `fn`. What comments, strings and characters hold doesn't count. Fewer than before in a file fails, so a rename passes.
- A new `#[ignore]` on a test fails like a skip marker, also one from `#[cfg_attr(…, ignore)]`. One that was there passes, also on a renamed test.
- Deleting a `.rs` file with tests fails like deleting a test file, wherever it is.

**JS/TS test files, and Python that doesn't parse** on either side (a new file is never compared), get a textual check, which is a heuristic: a test is a `def test…`, or a named `it("…")` / `test("…")` (any `.skip`/`.only` suffix). One with `.each(…)("…")` or in a loop counts once. In JS/TS fewer than before fails, naming those that are gone, and a rename passes; Python that doesn't parse is compared by name. A marker is one of `pytest.mark.skipif`, `pytest.mark.skip`, `pytest.skip(`, `unittest.skip`, `unittest.expectedFailure`, `xfail`, `xdescribe(`, `xit(`, `.skip(`, `.only(` anywhere on an added line, so `it.skip(`, `test.only(` and `describe.skip(` fail, and so does a comment containing one. `.only` counts because it silently stops every other test in the file. A Python file that no longer parses doesn't crash the guard; it is checked this way, and the lint and test gates report the syntax error. A rename git detects keeps its tests, so moving a file passes.

**A test that moved** to another file of the same ticket isn't removed (`_losses`), in every language: its name is new in the other file, which is a test file of the same language, and all changed files together have no fewer tests than before. A test file that is deleted passes when every one of its tests moved. A marker that moves along to another file still counts as added there.

**Allowed:** a test file matching one of the ticket's [`allow_deletions`](ticket-format.md#allow_deletions) globs is exempt from all of the above: a ticket allowed to delete the file is allowed to gut it. Nothing else allows a removal: a "Done when" item that names the test file or the test no longer exempts it (T62), since `Done when` is ticket text the planner writes and only the validated field can authorise a deletion. When one does name it (the exact repo path or test name), the message says the removal looks intended and points at `allow_deletions`. A marker belongs to the test on its line, a few lines below it (a decorator) or else the nearest one above. Ticket text is only matched, never run.

Messages name the file, what was found and the way out, one per line:

```text
Deleted test file backend/tests/test_old.py; add it to the ticket's allow_deletions if this removal is intended
Removed tests in backend/tests/test_review.py: 2 test functions before, 1 after (no longer found: test_limit_at_50hz); add the file to the ticket's allow_deletions if this is intended
Added pytest.mark.skip in backend/tests/test_review.py:12 (test_limit_at_50hz); add the file to the ticket's allow_deletions if this is intended
Deleted test file backend/tests/test_old.py; the ticket's Done when names it, so this looks intended, but it must be declared in the ticket's allow_deletions to be permitted
Removed test adds two in src/sum.test.ts; add the file to the ticket's allow_deletions if this is intended
Coverage is more than the tolerance below the high-water mark: measured 98.3%, high-water mark 99.4% (best of the last 3 merges), tolerance 1.0 points, floor 85%; the lowest that passes is 98.4%
```

### Coverage

With `gates.coverage_report` set (a repo-relative path the test command writes), the guard reads the ticket's total after the test gate passes: Cobertura XML (the root tag's `line-rate`, read with a regex, never an XML parser), coverage.py's JSON (`totals.percent_covered`) or Istanbul's `coverage-summary.json` (`total.lines.pct`). A path that leaves the worktree counts as missing. The total goes into the attempt's `gates.json` as `coverage`, and the whole check as `coverage_check`.

**An old report is deleted first** (734). Before the gates run in a ticket's worktree, on an attempt, after a format repair and again at integration, SpoolHQ deletes the file at that path, so one found after the test gate was written by this gate run, not left over or planted by the agent. It never deletes a file git tracks, a symlink's target (the link itself goes) or anything whose folder resolves outside the worktree. `spool gates run` works on your checkout and deletes nothing. A report that was deleted and written again is also the reviewer's [evidence for a coverage item](review.md#the-coverage-report). What remains: the ticket's own test code writes the report, so it can still be made to lie, to this check and to the reviewer.

The check fails only when the total is:

- below `gates.coverage_floor` (default 0: no floor), which no tolerance or mark overrides; or
- more than `gates.coverage_tolerance` points (default 1.0) below the project's **high-water mark**. A tolerance of 0 fails any drop.

**The high-water mark** is the highest total among the last `gates.coverage_window` merged tickets (default 3; fewer while the history is shorter). Every ticket is measured against it, not against the last merge, so coverage can lose at most the tolerance per window, not per ticket. The window only slows erosion; what bounds it is `gates.coverage_floor`, so set one: without it, coverage can slide for as long as tickets keep landing at the limit. An old high ages out after that many merges. Only a merge moves the window: if no ticket can meet the mark, nothing ages out, and it takes a reset, a smaller window or a larger tolerance.

Each merge's `integrate` event records the total in the `gates.json` that landed (the integration's gate rerun when main had moved, else the approved attempt's), and the mark before and after when it moved. The mark is read from those events in `state.db`, which is in the workspace, outside every worktree. Merges with no total don't count. The first merge with a total sets the mark; until then only the floor applies. A project from before the mark starts at the total in its `<workspace>/coverage.json`, which is only read.

**Resetting it:** `spool coverage reset <project> [--reason "…"] [--yes]` is for a project that loses coverage on purpose, such as by deleting a well-tested module. It prints the mark now and after, and asks. A ticket [stopped for no progress](run-loop.md#failure-classes) on coverage names the command in its reason. The new mark is the last merge's total, and history starts again from there; if that already is the mark, the mark is cleared, and only the floor applies until the next merge sets it. Without `--yes` and a terminal it changes nothing. The reset is a `coverage.reset` event on the project's latest ticket run, shown by `spool runs list` and `spool runs show` and in that run's transcript.

A run can't reset the mark: there is no API route, and the command refuses inside a worktree or where `SPOOLHQ_IN_RUN` is set, as it is for every agent and gate. That stops the command, not code determined to clear the variable or edit `state.db` itself: gates run as you. On Linux the [sandbox](#sandbox) hides the SpoolHQ home from them; elsewhere, or with it turned off, nothing does.

A configured report that is missing or unreadable **fails** the guard once there is a mark or a floor, with `Coverage report backend/coverage.xml wasn't written; the test command must write it`: a ticket can't skip the check by no longer writing the file.

The guard's output always has the check's line. The Gates tab shows its numbers under the Test guard row, and `spool runs show` prints it per attempt:

- `Coverage passed, 0.4 points to spare: measured 98.8%, high-water mark 99.4% (best of the last 3 merges), tolerance 1.0 points, floor 85%`
- `Coverage is below the floor: measured 84.9%, high-water mark 86% (the last merge), tolerance 1.0 points, floor 85%; the lowest that passes is 85%` (a total that fails both ways names the floor)
- `Coverage not compared: no gates.coverage_report in project.yaml`
- `Coverage not compared: the test gate didn't pass`
- `Coverage not compared: backend/coverage.xml is missing or unreadable` (only with no mark and no floor)

## Secret scan

The sixth gate, `secret_scan` ("Secret scan"), checks every **added** line of the ticket (`scan_secrets` in `services/gates/secrets.py`). It runs with the other gates, before review, so a hit goes back to the implementer and never reaches the reviewer's prompt or main. Patterns, first match per line:

| Name | Matches |
| --- | --- |
| `private key` | `-----BEGIN … PRIVATE KEY-----` |
| `AWS access key id` | `AKIA` or `ASIA` and 16 capitals or digits |
| `GitHub token` | `ghp_`, `gho_` or `github_pat_` and 20+ token characters |
| `Anthropic key` | `sk-ant-` and 20+ characters |
| `OpenAI-style key` | `sk-` and 20+ characters |
| `Slack token` | `xoxa-`, `xoxb-`, `xoxp-`, `xoxo-`, `xoxs-`, `xoxr-` and 10+ characters |
| `secret assignment` | a name containing `key`, `secret`, `token` or `password` (any case) assigned (`=`, `:`, `:=`) a quoted value of 16+ characters without spaces; a value starting with `/`, `~` or `.`, or holding `$ { } < >` (a path or a template), doesn't count |
| `high-entropy string` | a quoted string of 32+ characters without spaces whose Shannon entropy is above 4.5 bits per character, outside lockfiles (`**/*.lock`, `**/*-lock.*`) |

A hit reads `Possible secret in config.py:3 (Anthropic key)`, one per line (at most 50, then `… and N more`). **The value itself is never printed**: not in the gate result, `gates.json`, the retry prompt, events, logs or the app. Every pattern runs in linear time (fixed prefixes, possessive quantifiers), since the agent controls the input.

**Redaction.** The same patterns (all but `high-entropy string`) are redacted in what SpoolHQ stores, as it is written: a match becomes `[redacted: <name>]` (for a private key, each line of its body) in agent events, `transcript.jsonl`, `diff.patch`, `gates.json` and gate logs, so the Run tab, the artifact API and the event stream never show it ([runs](runs.md#redaction)). A high-entropy value is redacted only once this gate flags it, in that attempt's files and events. The worktree and the ticket branch keep the original file, so the implementer's retry (or you) can fix it; **Discard** removes both.

**Allowed:** files matching `gates.secret_scan_allow` (globs, default `[]`, for fixtures with fake keys), and any line carrying the comment `spoolhq:allow-secret`.

## Bug proof

The last gate, `bug_proof` ("Bug proof"), runs a bug ticket's tests on the code **without** the fix, where at least one has to fail (T146, `services/runloop/bug_proof.py`).

**Who has it.** Only a ticket whose brief is a [bug](planner.md#planning-a-bug) that can be read. A setup ticket, a feature's ticket and any other don't have it in their list at all. It runs in an attempt once install, lint and test passed on the branch, otherwise it is `skipped`.

**What it does:**

1. It takes the files that the branch adds, changes or renames and that match `gates.test_paths`, since the merge base with main, so main merged into the branch never counts. Files of the plan, acceptance cases and lockfiles don't count either.
2. It makes a temporary detached worktree of the merge base, `<worktrees>/<project>/T000`. That is never a ticket's id, so the clean-up at the next start removes one that a crash left behind. Windows may release a folder a moment after its processes were stopped, so there the removal is tried again for at most 5 seconds.
3. Git writes the files there as they are in the branch's last commit. A link on the way is replaced, not followed, and a path that leaves the worktree is refused. A changed file that is itself a link is left out, and the reason says so. The old path of a renamed test goes, as in the branch.
4. `install` and then `test` run there, each [as in any gate](#what-runs): the same sandbox, environment, timeouts, cap, redaction and cancelling. Their logs are `<attempt>/bug_proof/install.log` and `test.log`.
5. The worktree is removed, whatever happened. Your checkout, the ticket's worktree and the branch aren't touched.

| On the code without the fix | Status |
| --- | --- |
| The test command passes | `failed` |
| It fails and names at least one test | `passed` |
| It fails and names none, or only whole files that can't be loaded | `not_checked` |
| It times out | `not_checked` |
| Install fails, or a program can't start | `not_checked` |
| No test file is changed | `not_checked` |
| The only tests changed are Rust tests in files that hold other code too | `not_checked` |

Its output starts with a line that says why, such as `1 test fails without the fix: tests/test_desk.py::test_limit`. Names are read as for [failing tests](#failing-tests), and for Jest from its `●` lines.

- **`failed` goes back** to the implementer like any other gate, with the [failure class](run-loop.md#failure-classes) `bug_proof`. The text says to write a test that does what the report says, expects what should happen and uses only what the code had before the fix.
- **`passed` isn't the last word.** Code knows only that a test failed there. Whether it failed because of the bug, and not for a function that the fix adds, is [the reviewer's](review.md#a-bugs-tests) to judge.
- **`not_checked` never stops a ticket by itself.** It is the reviewer's to judge too.
- **It is used again.** The result is kept in `gates.json` with the merge base, a hash of the files and the two commands. While all are the same, the next attempt of the run takes it, and its reason ends in `(as in attempt 1: nothing it depends on changed)`. A run that was stopped keeps none.
- **A merge doesn't repeat it.** When main moved and the other gates run again, the result of the approved attempt stays.

What it can't see: a file that a test needs but that doesn't match `gates.test_paths`, such as a fixture beside a test in `src/`, isn't put there. A test that fails now and then can fail there by chance. Code only names the tests that failed, so a test that failed on main before counts too.

## No shell

A command is split by POSIX shell rules (`split_args`, so `pytest -k "adds two"` is three arguments) and run as an argument list. On Windows a backslash is a path separator, not an escape, so `.\scripts\fmt.cmd` and `"C:\My Tools\fmt.exe"` keep theirs. The program is looked up with `shutil.which` on the gate's scrubbed `PATH`, or in the worktree when it names a folder (`./scripts/fmt`). Nothing is expanded: `$HOME` or `*.py` reach the program literally.

Shell syntax is refused when `project.yaml` is validated, and again before a gate runs. Any of `&&`, `||`, `|`, `;`, `>`, `<`, `` ` `` or `$(` gives:

```text
project.yaml: commands.test: shell syntax isn't supported; put it in a justfile recipe
```

A command with an unclosed quote gives `project.yaml: commands.test: can't be split into arguments: No closing quotation`. A program that isn't on `PATH` gives the `error` status with `gate 'test': program 'just' not found on PATH`.

**On Windows, prefer forward slashes** (`./scripts/fmt.cmd`): they work everywhere, while a command the implementer may run (all but `install` and `start`) is refused by the [agent policy](agents.md) when it holds a backslash, which the agent's Bash would read as an escape. Windows can't start a `.ps1` by itself; declare `powershell -File ./scripts/fmt.ps1`.

### A fresh data directory per run

An app that keeps its data in the worktree carries it from one gate run to the next: T11's worktree held 60 demands after ten runs, so a case that creates three and counts them could pass only the first time (decision 665). So every gate that starts the application (acceptance, smoke, and the [template contract check](templates.md#the-contract-check)'s `start`) gets **its own new, empty directory** in the system temp folder (`spoolhq-data-*`), outside the worktree, passed to the app as `SPOOLHQ_DATA_DIR` in its environment and removed when the gate ends, also on a failure, a timeout or a cancel (`services/gates/datadir.py`). Two gates in one attempt never share one, and the acceptance gate makes a new one for [each start of the app and each command case](#acceptance). The worktree's own data, such as `fastapi-react`'s `backend/app.db`, is never read, reset or deleted by SpoolHQ; an app that honours the variable simply never opens it during a gate. Keeping state under it is part of the [template contract](templates.md#spoolhq_data_dir).

The acceptance log starts with `data directory: each start of the app and each command case had its own SPOOLHQ_DATA_DIR, new and empty at the start`, and a failed or not-checked gate's excerpt includes that line, so a wrong count is never leftover data.

**An app that ignores it is never a pass** (decision 666). If any `before` step's `POST`, `PUT`, `PATCH` or `DELETE` got a 2xx and that case's own directory is still empty once its app is stopped, the app keeps its state somewhere else and the cases can't be repeated: the gate is `not_checked`, whatever the cases said, its excerpt starting `not checked: the project does not keep its state under SPOOLHQ_DATA_DIR, so case results are not repeatable: …` and saying what to change. The check is structural only: SpoolHQ reads no response text and no project file to guess where the data went, and names no case as affected. `GET`, `HEAD` and `OPTIONS` steps, and the last request of a case, don't count. `spool run`'s gates line reads `? acceptance not checked: …` instead of `✓ passed`, and the Gates panel opens the row with its reason.

## Environment

Gates run code the agent wrote, so they get a scrubbed environment:

- The same allowlist as the agent ([agents](agents.md#the-environment-allowlist), in `core/agent_policy.py`): `PATH`, `HOME`, user, locale, temp, XDG, D-Bus, proxy and CA variables, and Windows' system variables.
- `SPOOLHQ_IN_RUN=1`, so `spool coverage reset` can refuse.
- Never `ANTHROPIC_API_KEY`, or anything matching `*_TOKEN`, `*_KEY`, `*_SECRET` or `*_PASSWORD`, even if the allowlist ever grows to include one.
- Always `CI=1` (no watch modes or prompts), `NO_COLOR=1`, `FORCE_COLOR=0`, `PY_COLORS=0` and `TZ=UTC`.
- Stdin is closed (`/dev/null`); stdout and stderr are merged.

## Sandbox

The gates run code the agent wrote. On Linux every project command the run loop starts therefore runs under [bubblewrap](https://github.com/containers/bubblewrap) (T118, `services/gates/sandbox.py`): the gates, the install before the first implement, `commands.lock` and the check of its recipe, the formatting repair, the acceptance gate, the gates after a merge with main, and `spool gates run`. **macOS and Windows have no gate sandbox yet**: gates there run with your own file access (macOS follows in T119).

| | In the sandbox |
| --- | --- |
| **Write** | the worktree, the project's gate cache, `SPOOLHQ_DATA_DIR`, a new `/tmp` that is removed afterwards, and `gates.sandbox.write_paths`. Everything else is read-only, the worktree's `.git` included, so git hooks and refs can't be changed. |
| **Read** | everything you can, except the paths the agent's commands are denied ([agents](agents.md#the-sandbox-is-required): `~/.ssh`, `~/.npmrc`, `~/.claude`, the SpoolHQ home, …), and `~/.codex`, browser profiles (`~/.mozilla`, `~/.thunderbird`, Chrome, Chromium, Brave), `~/.password-store`, shell history, and `/run`, so no session bus, keyring or container socket there. A denied folder looks empty; a denied file gives "Permission denied". The full lists are in `core/denied_paths.py`. |
| **Network** | `install` (as a gate and before the first implement) and `commands.lock` only. Lint, format, test, smoke and the acceptance gate's command cases have none, but their own private loopback works, so a test can start a server and call it. The acceptance gate's `start` command shares the host's network, because SpoolHQ sends it the requests. |
| **Processes** | its own process list, no capabilities. When the command ends, everything it started ends too. |

`XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS` and `CLAUDE_CONFIG_DIR` are removed from the environment.

**The gate cache** is `~/.cache/spoolhq/gates/<project>` (under `XDG_CACHE_HOME` when set). Package managers keep their downloads there instead of in your home: uv, pnpm, npm, Cargo, Go, Gradle, and Playwright's browsers. So the first install of a project downloads everything again. It is safe to delete when no ticket is running, paused or blocked; the next install fills it again. The agent's commands can read the pnpm and Cargo folders in it, not write them ([agents](agents.md#the-projects-own-commands)). A cargo login (`credentials.toml`, `credentials`) in it is denied to the gates and the agent, as in `~/.cargo`. (A worktree that is kept links to it, for example its `.venv` to uv's Python, until its install gate runs again.)

**When a gate needs more**, change `gates.sandbox` in [project.yaml](project-yaml.md); a run reads it when it starts or resumes:

- the network for a gate: `network: [test]`;
- another folder to write: `write_paths: [~/data/fixtures]`;
- a denied file, such as a private registry's login: `read_paths: [~/.npmrc]`. Every gate can then read it, and so can the code the agent wrote;
- none of it: `enabled: false`. The gates then run with your own file access.

**It never falls back.** Before a run starts, resumes or continues after an unblock, SpoolHQ runs `true` in the project's real sandbox. If that fails, the request is refused with bubblewrap's own message and the fix, and nothing changes. The same check comes before every command; one that fails there pauses the run without using a retry, like a [lost agent](run-loop.md#every-role-is-checked). On Fedora: `sudo dnf install bubblewrap`; on Debian and Ubuntu: `sudo apt install bubblewrap`. Ubuntu 24.04 also blocks user namespaces for programs without an AppArmor profile (`setting up uid map: Permission denied`): give `bwrap` one that allows `userns`.

**No sandbox is always said**: `gates.json` has `"sandbox": {"kind": "bubblewrap"}` or `{"kind": "none", "reason": …}`, the run's gates line ends in `no sandbox: <reason>`, and `spool gates run` prints it.

**Outside it on purpose**, because you chose the command and no agent wrote the code: the **Test** button, creating a project, and the [template contract check](templates.md#the-contract-check).

What stays open:

- A command with the network (install, lock, `start`, and any gate in `network`) can read every file that isn't on the denied lists, send it anywhere, and reach services on your machine's localhost. An install runs the packages' own scripts.
- A Unix socket outside `/run` that you can reach, such as Docker Desktop's in `~/.docker/desktop`, can still be connected to: a read-only file system doesn't stop that.
- All tickets of one project share the gate cache, so one ticket's install or tests can change what a later one uses.
- macOS has no gate sandbox until T119, and Windows has none.

What can't work in it:

- An install script that writes git hooks (husky, `pre-commit install`) fails or does nothing, because `.git` is read-only.
- A `start` command must stay in the foreground: what it leaves behind ends with it.
- A worktree whose `.git` is a symlink, or that contains a denied path, is refused.

## Timeouts

`gates.timeouts` in `project.yaml` sets each gate's limit in seconds (each 10–7,200; defaults install 600, lint 300, test 900); the smoke gate's is `gates.smoke.timeout_s` (1–7,200, default 300). When it passes, the whole process tree is stopped (`services/gates/tree.py`):

- **POSIX:** the command starts in its own session (process group); SIGTERM goes to the group, then SIGKILL after 5 s.
- **Windows:** the command starts suspended, joins a Job Object and resumes, so everything it starts is in the job, and `TerminateJobObject` stops it all at once. Only if the job can't be set up, `taskkill /T /F /PID <pid>` is the fallback, which misses a child whose parent already exited.

Anything a command leaves running after it exits is stopped the same way, on every system, and the gate keeps the command's exit code. If something outside the group or job still holds the output pipe when the time is up, the gate counts as timed out.

## Output

- stdout and stderr are read as bytes, decoded as UTF-8 with invalid bytes replaced, ANSI escape codes stripped and `\r\n` turned into `\n`.
- The full output streams to the log file, capped at 20 MB: the line that would go over is replaced by `[output cut at 20 MB]` and `output_truncated` is set. The process is still read to the end, so it never blocks on a full pipe, and `output_lines` counts every line it printed. Nothing over the cap is kept in memory. When the log is cut, the excerpt comes from the first 20 MB.
- Passing gates have an empty excerpt and no failing tests.

### The excerpt

Each gate has its own budget of 8,000 characters (`EXCERPT_CHARS`); gates never share one.

- **25% slack.** Output up to 10,000 characters (`EXCERPT_CHARS * SLACK`) is kept whole. In the dogfood run a log 23 characters over the old limit lost the errors that blocked its ticket.
- **Diagnostics first.** Output over that is cut, and the budget goes, in this order, to:
  1. every diagnostic, each whole or not at all: the line `_priority` matches plus the lines that belong to it (indented lines, ruff's `-->` location and `44 |` source context, `help:` and `note:` lines, up to a blank line, the next diagnostic or 40 lines; an eslint error also keeps the bare path line it sits under). All that a failed Rust test printed is one diagnostic: from `---- <name> stdout ----` to the next such line or `failures:`, within the same 40 lines; a panic outside such a part, or further down in it, is one up to a blank line or its backtrace note, and what passing tests printed (`successes:`) is none,
  2. the first 20 lines (at most 1,200 characters),
  3. the last 40 lines (at most 3,000, or the rest of the budget when no line is a failure),
  4. the 30 lines before the first failure (at most 1,500).

  Only other lines are cut, marked `[… N lines cut …]`; a blank line between two kept diagnostics stays a blank line. Lines of a diagnostic that didn't fit are never used as head or tail filler, so no diagnostic is split. A single huge non-diagnostic line keeps its start and ends in `…`.
- **The log path.** Every excerpt from a gate with a log ends with `[full log: runs/T01/004/lint.log]`, the path relative to the workspace (`run_gates(…, log_root=)`; the full path without it, as in `spool gates run`). When diagnostics didn't fit, that line is `[… 312 more errors not shown; full log: runs/T01/004/lint.log …]` instead. `excerpt_trimmed` is set only when lines were cut.
- **A total across gates.** All failing gates of an attempt share 21,000 characters in the next prompt (`EXCERPTS_TOTAL`, `fit_excerpts`, applied when the retry's prompt is built). Under it nothing changes. Over it each gate gets the same share and only the longest are cut, again by these rules, keeping their diagnostics first and their last line, with the dropped count adding up.
  - **Shrunk excerpts are labelled.** The cut is made from the stored excerpt, not the log, so the excerpt starts with `[shrunk to fit alongside 1 other failing gate; full log: runs/T01/004/lint.log]` and its new markers read `[… N excerpt lines cut to fit, not log lines …]`. `[… N lines cut …]` markers it already had still count log lines.
  - **A floor per gate.** While the share would be under 1,000 characters, the longest gate still to cut becomes one line, `[output left out for room: 34 diagnostics; full log: runs/T01/004/lint.log]`, and the others share the room again; a short gate stays whole. Every gate is a summary only when none can keep 1,000.

`_priority` recognises diagnostics by their shape, not the tool's name: pytest `FAILED`/`ERROR` and `E   ` lines, tracebacks, Vitest and Jest `FAIL`/`×` lines, Rust's `---- <name> stdout ----` and `thread '…' panicked at`, `error[`, tsc's `path(line,col): error TS…`, mypy's and gcc's `path:line: error:` (and ruff's concise `path:line:col: E501 `), ruff's `rule-name: message` and `  --> path:line:col`, eslint's `  line:col  error  message  rule`, and any `error:`.

The prompt renderer caps each excerpt again at 10,500 characters ([context](context.md)), above the slack and the footer, so a kept log reaches the implementer whole.

### The first failure line

The first line matching the strongest kind present (case-sensitive), in this order:

1. pytest: `FAILED ` or `ERROR ` at the start of the line
2. `Traceback (most recent call last)`
3. Vitest / Jest: `FAIL ` at the start of the line, or a line starting with `×` or `✗` (leading spaces allowed, since both indent them); Rust: `---- <name> stdout ----` or `thread '…' panicked at`
4. `error[` (Rust), ` error TS` (TypeScript), `: error:` (compilers, mypy)
5. `error:` anywhere

So a pytest `FAILED` line wins over an earlier `error:` line.

### Failing tests

Extracted in output order, without duplicates:

- pytest: `FAILED <node id>` and `ERROR <node id>` lines; the node id runs to ` - ` or the end of the line.
- Vitest: `FAIL <file> > <test name>` lines, kept as `<file> > <test name>`.
- `cargo test` (`gates/rust_tests.py`): the last `failures:` list of each test binary, or its `test <name> ... FAILED` lines when the run was cut off before it. Each name gets the source from the `Running <source> (<path>)` line above, like `tests/cli.rs: cli_fails` and `src/lib.rs: tests::bad_value`, or `doc-tests <crate>: …`; without such a line it stands alone. A source that several binaries of the run share gets the binary's name without its hash: `src/lib.rs (my_crate): tests::a`.
- `cargo nextest`: `FAIL [   0.008s] (2/3) <crate> <test>` lines, kept as `<crate> <test>`.
- Anything else: none.

They come after each other in that order of tools. They become `failing_tests` in the retry prompt's previous attempt ([context](context.md)).

## "Done when" items that name a command

`check_done_when(done_when_lines, commands, run)` looks for a backticked command followed by the word `passes`, as in `` `just test` passes ``. If the backticked text exactly equals one of the configured commands, the item's status is that gate's result (`format_check`'s is the format gate's) (`passed`, or `failed` for any other status). Anything else, such as `` `rm -rf ~` passes ``, is `not_a_gate`: it is **never run**, because ticket text is untrusted, and the reviewer judges it. Items without a backticked command followed by `passes` are left out. `gate_checked` builds the reviewer's `gate_checked` from it: an item that says nothing else takes the result whole (705); in any other, and in an item whose check is `gate:<name>`, the gate proves only what the case file's [`gate_asserts`](#acceptance) says (704). The name is only looked up among the run's results, never run.

## `spool gates run`

```sh
uv run --directory daemon spool gates run my-app [--path <dir>]
```

Runs the gates in `--path` (default: the project's repository, as checked out) and prints the log folder (a new temporary folder), one line per gate, with the pages and notes under `ui_shell`, then each failing gate's excerpt and failing tests. No ticket is the current one here, so only the done ones count for the [due pages](#pages-and-the-app-shell):

```text
logs: /tmp/spoolhq-gates-k2j4
sandbox: bubblewrap
✓ install  just install  3.1 s
✓ lint  just lint  4.2 s
✗ test  just test  exit 1  12.8 s
```

It exits 0 when all gates pass and 1 otherwise.
