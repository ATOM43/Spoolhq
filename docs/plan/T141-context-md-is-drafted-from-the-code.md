### T141 · CONTEXT.md is drafted from the code

SpoolHQ writes the first `CONTEXT.md` of an existing project from its code, and the user corrects and confirms it. *Depends on: T162 · 4 h*

- **The answer of the model** is one block `<description>` with JSON, and code turns it into the text: `summary` (1 to 3 sentences), `features` (1 to 40 of `name`, `what` and `files`, 1 to 5 paths that show it), `structure` (up to 20 of `path` and `what`), `data` or null, `outside` (services it talks to), and `unconfirmed` (up to 20 of `claim`, `source` and `why`). ([design](../design/open-project-and-the-plan-in-the-repository.md))
- **The checks, all in code.** Every path is a file or folder in the commit that is described, never absolute or with `..`. A feature needs at least one file that isn't documentation (`.md`, `.rst`, `.txt`, `docs/`), otherwise it goes to `unconfirmed` with its file as the source. A wrong path is dropped, and a feature that loses all its files goes to `unconfirmed`. When the shape can't be read, or no feature is left, there is one retry with the reason, then the job fails with "The description couldn't be read". Each text is one line of plain text with a length limit, the whole text has at most 16,000 characters, and known secrets are redacted.
- **The text**, in this order: `# <project>`, the summary, `## Features` (one `###` for each, its text, a line `Files: …`), `## How it is built`, `## Data`, `## Other services`, `## Commands`. Empty parts are left out. The commands come from the project's settings, never from the model. `unconfirmed` isn't in the text.
- **The run.** `services/planner/describe.py` and the prompt `describe.md.j2`, with the planner's backend, model, limits and read-only policy. It gets the code map, the top folders and the names of the documentation files, and reads the rest by itself. It describes only what the code does today, and never plans, praises or judges. The examples in the prompt are about an invented library lending app. It describes the commit that is checked out; a note says when uncommitted changes may be in the text.
- **The job** is like `DraftJobs`, one at a time for each project, with its own kind `describe` in the run log, its usage and its transcript. It refuses to start, with the reason, when a run, planning or drafting is going, the plan is being moved, or the planner's agent isn't ready. Its steps are shown: getting Graphify, mapping the code, reading the project. The result goes into the draft of `CONTEXT.md` on the machine, also when the app is closed. If the user wrote something meanwhile, their text stays, and the job says so. After a failure or cancel the text is as it was. A daemon that stops ends it as cancelled.
- **What is confirmed.** `describe.json` in the run data says that the text comes from a description, with `confirmed`, the commit and `unconfirmed`. Until the user confirms, no agent gets the text. **Confirm** commits `CONTEXT.md` with `docs: describe the project` when the plan is in the repository, and then marks it; with the plan on the machine it only marks it. A text that the user wrote in an existing project is confirmed the same way when the plan is in the repository. When a commit fails, nothing is marked. An empty text can't be confirmed, and emptying the text removes the mark. One function `context_state` answers `missing`, `unconfirmed` or `confirmed`. A new project works as before.
- **When it is offered.** One function decides: the project has no template, its default branch has files besides SpoolHQ's own, and there is no confirmed text.
- **Generate plan** is disabled while the text comes from a description, confirmed or not: "This text says what the project does today. Use “Describe it” for something new". The API and `spool plan generate` refuse it with the same reason. "Describe it" works before and after.
- **API and CLI.** Routes to start, read, cancel and confirm; `ProjectDetail` gets the state and whether it is offered. `spool context draft|confirm|show <name>`; `draft` shows the steps and waits, Ctrl+C cancels.
- **The app.** An empty Spec tab offers "Describe it from the code" and "Write it myself". While it works: the steps, the time and "Cancel", with the editor locked. Then a bar over the editor with "Confirm" and "Draft again", and below it "Couldn't be confirmed in the code". Confirm says before it commits where the text goes and who can read it. After an error: the reason, "Try again" and "Write it myself".
- If it gets over about 1,000 changed lines without tests, docs and generated files, the app part becomes its own ticket right after this one.

Done when:

- [x] A repository with code gets a draft that names its real features and commands, also without documentation
- [x] Every feature in it names a file that exists; what only the documentation claims is listed apart
- [x] Nothing in the repository runs or changes before the confirmation, and no agent sees an unconfirmed text
- [x] A failed or cancelled run leaves the text as it was, and writing by hand stays possible
- [x] Generate plan can't plan the description of what exists
- [x] The app shows every step, or that part has its own ticket
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Built for the daemon, the API and the CLI. That part alone is over the limit of about 1,000 lines, so the app part is [T164](T164-context-md-from-the-code-in-the-app.md); the app only says why Generate plan is disabled.

- **The answer** is read and checked in `services/planner/describe.py`, which also writes the text. `asking.py` has the "ask once more with the reason" that drafting tickets already had, now used by both.
- **The state** is in `services/projects/context_state.py`, with the mark in `description.py`. `spec_text`, `has_spec` and `read_spec` leave an unconfirmed description out, so no prompt has it. Moving the plan doesn't commit one either.
- **The job** is `services/runloop/describing.py`. A deletion and a move of the plan wait for it.

**Real runs** on 2026-12-31 and 2027-01-01 (the last row), in clones of this repository. Nothing in a repository changed.

| Run | Time | Tokens (weighted) | Features | Result |
| --- | --- | --- | --- | --- |
| Claude Code, `claude-opus-5-6` | 192 s | 419,146 | 40 | No wrong feature found in a spot check. It listed three outdated claims of the READMEs apart |
| Claude Code, all documentation deleted | 331 s | 861,104 | 39 | Nearly the same features; nothing unconfirmed |
| Codex, `gpt-6-luna` | 72 s | 29,167 | 8 | Read little. "Move and delete tickets" is wrong; coverage, secrets, dependencies and updates are missing |
| Claude Code, without documentation, changed prompt | 99 s | not finished | none | Ended at the account's usage limit; the job failed with the reason and the text stayed |
| The same again, 2027-01-01 | 151 s | 440,891 | 34 | No cut words. Every feature's paths exist and the figures checked were right; some features are merged |

The first two texts were cut in the middle of a word, because 40 features filled the 16,000 characters. Texts are now cut at a sentence and only as far as needed, and the prompt says how much room there is and that every action it names must have been seen in the code. The last run confirmed both. **Shortening can still drop real details without saying so**: "Plan check, next ticket and progress" lost its sentence about `spool plan next` and `spool plan summary`. Showing that is part of [T164](T164-context-md-from-the-code-in-the-app.md).

Decisions 961–965.
