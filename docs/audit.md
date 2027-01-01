# The audit

`spool audit run my-app` says what is wrong with a project's code, as far as code can measure it. No model is asked and nothing is judged: each result is a number or a fact. The app's part is [T155](plan/T155-clean-up-in-the-app.md), what an agent reads is [T173](plan/T173-the-audit-what-an-agent-reads.md), and secrets in git's history are [T174](plan/T174-the-audit-secrets-in-gits-history.md).

```sh
uv run --directory daemon spool audit run my-app            # measures, then prints the report
uv run --directory daemon spool audit show my-app --all     # the last report, every finding
uv run --directory daemon spool audit show my-app --json    # as the API answers it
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

- **Files** leave out links, binary files, lockfiles, minified files and folders of other people's code such as `node_modules`. `gates.max_file_lines_exempt` counts as it does in the gate. A file over 20 MB isn't read.
- **Secrets**: `gates.secret_scan_allow` and the `spoolhq:allow-secret` comment count as they do in the gate. Allowed ones are only counted.
- **Uncertain secrets** are findings of the kind `maybe_secret`, below the certain ones: every hit of the high-entropy pattern and of a secret assignment, since both also match names and paths, and every hit in a test or in documentation (`.md`, `.rst`, `.txt`, `docs/`), where a key is mostly made up. The secret gate of a ticket makes no difference between the two.
- **The commands** run [as the gates do](gates.md): in the sandbox, with the same environment, timeouts, output cap and redaction. Commands that [aren't confirmed](project-yaml.md#confirming-the-commands) never run, and each part says so. Lint and tests need an install that passed, and coverage needs tests that passed. Lint or tests that take too long are `failed`, not a finding.
- **No log is kept.** When a command fails and names no file or test, run `spool gates run my-app` to see its output.

### Import cycles

They come from [Graphify's graph](codegraph.md#imports-for-the-audit), so they need a code map on this system. Without one the part is `not_measured`, with the map's own reason. They are right for Python, JavaScript and TypeScript; other languages aren't looked at.

- Counted: an import at the top of a file, of another file of the repository, also through `tsconfig.json` paths, an `index.ts` or a re-export.
- Not counted: an import for types only (`TYPE_CHECKING`, `import type`), one inside a function, a dynamic one, and a file that imports itself. None of them makes a cycle when the code loads.
- Missed: a line that imports only constants from a package's own `__init__.py`. Graphify writes it like an import of a module in that package.

## Findings

Each has an id, a kind, a weight, a file and a line or none, one sentence, and the source `measured`. The weight is fixed by the kind, worst first: a secret, a failing install, a failing test, no tests, an import cycle, a long file, an uncertain secret, lint. Within a kind the larger number comes first, then the path.

The id is made from the kind, the file and the rule or test, never from a line, a number or a time. So the same fault keeps its id when it moves in its file. In a renamed file it is gone once and new once.

At most 500 findings are kept, the worst ones. The report says how many more there are of each kind.

**A secret's value is never kept, printed or logged**, nor a part of it. It is only compared in memory. When a path or a test's name has the value in it, it is replaced there.

## The report

It is `.spoolhq/audit/<number>.json` in the project's run data, never in the repository. The last 10 are kept. A cancelled audit, or one that a restart cut off, leaves no report and no worktree.

Reading the last report compares it with the one before. Nothing of that is stored:

- **new**, **gone** and **left**: the findings, by their id
- **not looked at**: a finding of the report before whose part wasn't measured this time. It isn't called gone.
- **not looked at before**: a finding that may not be new, because its part wasn't measured last time
- every number before and now

## The job

`AuditJobs` (`services/runloop/auditing.py`) runs it on a daemon thread, recorded as a [run](runs.md) of the kind `audit` with one step per part and no tokens. It is refused while a run is active, while a plan, a description or a command check goes on, or while the plan is being moved. While it goes on, it refuses all of those.

The code is `services/audit/`: `look.py` reads the commit, `files.py`, `secrets.py`, `cycles.py` and `commands.py` measure, `parts.py` runs them in order and cleans the report, `model.py` has the findings and the order, `store.py` keeps the reports and `compare.py` compares two.

## API

| Route | What it does |
| --- | --- |
| `POST /api/projects/{name}/audit` | start one: 202 with the job, or 409 with the reason |
| `GET /api/projects/{name}/audit` | `{job, report, comparison}`: the latest job since the daemon started, the last report and what changed since the one before; each null when there is none |
| `POST /api/projects/{name}/audit/cancel` | stop it; answers with the job when it ended |
