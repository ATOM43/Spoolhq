# The audit

`spool audit run my-app` says what is wrong with a project's code. First code measures: each result is a number or a fact. Then an agent [reads the worst files](#what-an-agent-reads) and adds what no tool can measure, and [you decide](#what-you-decide) what counts. The app's part is [T155](plan/T155-clean-up-in-the-app.md), and secrets in git's history are [T174](plan/T174-the-audit-secrets-in-gits-history.md).

```sh
uv run --directory daemon spool audit run my-app            # measures and reads, then prints the report
uv run --directory daemon spool audit run my-app --wish "Nobody dares to touch the orders"
uv run --directory daemon spool audit run my-app --measure-only   # no agent
uv run --directory daemon spool audit show my-app --all     # the last report, every finding
uv run --directory daemon spool audit show my-app --json    # as the API answers it
uv run --directory daemon spool audit leave-out my-app 3c971ebaf176 [--undo]
uv run --directory daemon spool audit target my-app [--file target.json|-] [--confirm] [--reopen]
```

`run` exits with 0 when the audit finished, whatever it found. It prints at most 30 findings. Ctrl-C cancels the audit.

## What is looked at

The last commit of the default branch, in a temporary detached worktree. Your checkout is never looked at or changed, and uncommitted work isn't seen. Files are read from git itself, so no link is followed, and no hook or filter of the repository runs.

## The parts

They run in this order. Each is `measured`, `not_measured` with the reason, or `failed` with the reason. One that fails never stops the others.

| Part | What it measures | A finding |
| --- | --- | --- |
| `files` | tracked text files and their lines, per ending (the 30 with the most lines) and per top folder | a file over `gates.max_file_lines` |
| `secrets` | the gates' [secret scan](gates.md) over every line | a file and pattern, with up to 5 lines |
| `cycles` | imports between the repository's files | a group of files that import each other, with its shortest cycle |
| `install` | whether the install command passes | it fails, or takes too long |
| `lint` | the problems that the lint command names | a file with problems; when it names none, the command |
| `tests` | the failing tests, and the time it took | a failing test; no test file; no test command |
| `coverage` | the total of `gates.coverage_report` | none: it is a number |
| `read` | what [an agent](#what-an-agent-reads) finds | a fault with its place |

- **Files** leave out links, binary files, lockfiles, minified files and folders of other people's code such as `node_modules`. `gates.max_file_lines_exempt` counts as it does in the gate. Files in `gates.acceptance_dir` and `.spoolhq/` are counted but never too long, since SpoolHQ writes them. A file over 20 MB isn't read.
- **Secrets**: `gates.secret_scan_allow` and the `spoolhq:allow-secret` comment count as they do in the gate. Allowed ones are only counted.
- **Uncertain secrets** are findings of the kind `maybe_secret`, below the certain ones: every hit of the high-entropy pattern and of a secret assignment, since both also match names and paths, and every hit in a test or in documentation (`.md`, `.rst`, `.txt`, `docs/`), where a key is mostly made up. The secret gate of a ticket makes no difference between the two.
- **The commands** run [as the gates do](gates.md): in the sandbox, with the same environment, timeouts, output cap and redaction. Commands that [aren't confirmed](project-yaml.md#confirming-the-commands) never run, and each part says so. Lint and tests need an install that passed, and coverage needs tests that passed. Lint or tests that take too long are `failed`, not a finding.
- **No log is kept.** When a command fails and names no file or test, run `spool gates run my-app` to see its output.

### Import cycles

They come from [Graphify's graph](codegraph.md#imports-for-the-audit), so they need a code map on this system. Without one the part is `not_measured`, with the map's own reason. They are right for Python, JavaScript and TypeScript; other languages aren't looked at.

- Counted: an import at the top of a file, of another file of the repository, also through `tsconfig.json` paths, an `index.ts` or a re-export.
- Not counted: an import for types only (`TYPE_CHECKING`, `import type`), one inside a function, a dynamic one, and a file that imports itself. None of them makes a cycle when the code loads.
- Missed: a line that imports only constants from a package's own `__init__.py`. Graphify writes it like an import of a module in that package.

## What an agent reads

**Code picks the files** (`pick.py`), at most 40, without a model. Each file gets up to one point for its findings by weight, its lines, the files that import it, and how many of the last 500 commits changed it: the square root of its share of the largest. Equal ones are in the order of their paths. Not picked are tests, documentation (so SpoolHQ's notes too), data such as `.json` or `.svg`, generated, vendored and minified files, and `.spoolhq/`. Without a code map nobody knows the importers, so they give no points.

**The run** is the planner's agent, read-only, in a fresh copy of the commit, since the project's commands ran in the first one. It has at most 60 turns and the budget per ticket, and one more attempt when its answer can't be read. Without an agent or a model, or while the project's settings [aren't confirmed](project-yaml.md#confirming-the-commands), the part is `not_measured`. When it fails, the measured report is kept. A cancel leaves no report. No transcript is kept: it would say where the holes are, and could hold a secret that only the scan knows.

**Its prompt**, `audit.md.j2`, can be replaced with `<workspace>/prompts/audit.md.j2`. Its variables, all already escaped:

| Variable | Contents |
| --- | --- |
| `files` | `text` (the files to read, worst first, each with its reasons) and `note` |
| `folders` | `text` (every folder with its files and lines) and `note` (how many were left out) |
| `measured` | The measured findings, at most 60, as JSON lines; no secret's value |
| `earlier` | The findings that an agent made before, at most 60, as JSON lines; empty when there are none |
| `structure` | The confirmed structure as JSON, else empty |
| `wish` | What bothers the user, else empty |
| `code_map`, `previous_error`, `shell_reads` | As for [describing a project](planner.md#describing-an-existing-project) |

**Its answer** is an `<audit>` block with `findings`, `target` and `earlier`. It is untrusted, and code checks it (`answer.py`):

- A finding is one of `security`, `layers`, `duplicate`, `dead_code` and `error_handling`, with a severity, a file, a line, a quote and a text. At most 40 are read.
- The file has to be a regular file of the commit, and the quote has to stand in one of its lines; only blanks at its ends don't count. Code takes the nearest such line. Anything else is dropped, and the part's number `dropped` says how many.
- A duplicate needs one more place that passes the same check.
- Each text becomes one plain line without secrets. The quote of a line that holds a secret is `[redacted]`.
- A folder of the structure may be new. One that leads out of the repository, also through a link, is dropped.

**In the next audit** the agent gets the earlier findings that you didn't leave out. One is gone only when the agent calls it fixed or when its file is gone. Otherwise it stays in the report with its id, also when its line changed, and is "not looked at" unless the agent said it is still there. An audit without the agent carries them on too.

## What you decide

It is `.spoolhq/audit/choice.json` in the run data.

- **Findings to leave out**, by the id that `show` prints. Later audits keep them apart, and `--undo` takes them back.
- **The structure to aim for.** `spool audit target my-app` prints it as JSON; `--file` takes a changed one. Once you `--confirm` it, later agents get it, propose no other one, and say how far the code is from it. `--reopen` lets the next audit propose again. Your own version stays there until you change it; the new proposal is in `show --json`.
- **What bothers you** (`--wish`, at most 2,000 characters) is given for one audit and kept in its report.

A file that can't be read is never taken as empty: it refuses an audit and a change until you repair or delete it. `take_all` in `choice.py` is for a run that nobody attends: it takes every finding that you didn't leave out before, and the proposed structure. Nothing calls it yet.

## Findings

Each has an id, a kind, a weight, a file and a line or none, one sentence, and the source `measured` or `read`. The weight is fixed by the kind and, for what an agent read, its severity. The whole order is one table, `ORDER` in `model.py`, worst first:

1. a secret; security, high
2. a failing install; a failing test; no tests; security, medium
3. an import cycle; error handling, layers, duplicates and dead code, high
4. a long file; those four, medium
5. an uncertain secret; security, low; those four, low
6. lint

Within a weight the larger number comes first, then the path.

The id is made from the kind, the file and the rule or test (for what an agent read, the quote without its blanks), never from a line, a number or a time. So the same fault keeps its id when it moves in its file. In a renamed file it is gone once and new once.

At most 500 findings are kept, the worst ones, and every one that an agent read. The report says how many more there are of each kind.

**A secret's value is never kept, printed or logged**, nor a part of it. It is only compared in memory. When a path or a test's name has the value in it, it is replaced there.

## The report

It is `.spoolhq/audit/<number>.json` in the project's run data, never in the repository. The last 10 are kept. A cancelled audit, or one that a restart cut off, leaves no report and no worktree.

Reading the last report compares it with the one before. Nothing of that is stored:

- **new**, **gone** and **left**: the findings, by their id
- **not looked at**: a finding of the report before whose part wasn't measured this time, or that the agent didn't look at again. It isn't called gone.
- **not looked at before**: a finding that may not be new, because its part wasn't measured last time
- every number before and now

## The job

`AuditJobs` (`services/runloop/auditing.py`) runs it on a daemon thread, recorded as a [run](runs.md) of the kind `audit` with one step per part and the tokens of the agent. It is refused while a run is active, while a plan, a description or a command check goes on, or while the plan is being moved. While it goes on, it refuses all of those.

The code is `services/audit/`: `look.py` reads the commit, `files.py`, `secrets.py`, `cycles.py` and `commands.py` measure, `parts.py` runs them in order and cleans the report, `model.py` has the findings and the order, `store.py` keeps the reports and `compare.py` compares two. For the agent, `pick.py` picks the files, `reading.py` runs it, `answer.py` checks what it says, and `choice.py` keeps what the user decided.

## API

| Route | What it does |
| --- | --- |
| `POST /api/projects/{name}/audit` | `{"wish", "measure_only"}`, both optional: start one: 202 with the job, or 409 with the reason |
| `GET /api/projects/{name}/audit` | `{job, report, comparison, choice, choice_error}`: the latest job since the daemon started, the last report and what changed since the one before, each null when there is none, and what the user decided. `choice` is null when its file can't be read, and `choice_error` says so. The ETag is the choice's |
| `PUT /api/projects/{name}/audit/choice` | `{"leave_out", "target", "confirmed"}` with `If-Match`; confirming without a `target` takes the proposed one. 409 for an unknown finding or nothing to confirm, 412 for an old ETag |
| `POST /api/projects/{name}/audit/cancel` | stop it; answers with the job when it ended |
