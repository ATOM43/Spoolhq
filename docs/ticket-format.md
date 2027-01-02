# Ticket file format

A project's plan is a folder of markdown files, one per ticket, in its workspace: `~/spoolhq-projects/<name>/tickets/` (see [Projects](architecture.md#projects)). Each file has YAML frontmatter that SpoolHQ reads and updates, and a free-form body that it reads but never rewrites.

The [planner](planner.md) writes them as `draft` tickets from the spec (`spool plan generate`), with a `## Purpose`, `## Scope` and `## Done when` body; you can also write them by hand. Drafts never run: `spool plan approve` moves them all to `ready`. A draft you edit is kept as it is when you re-plan.

## Example

File `tickets/T04-project-workspace.md`:

```markdown
---
id: T04
title: Project workspace and settings
phase: 1
depends_on: [T02]
status: ready
estimate_h: 2
review_required: false
tracker_ref: null
---

## Scope
- Create the workspace folder and `project.yaml`.

## Done when
- [ ] `spool init` creates the workspace
- [x] Errors name the field
```

## File names

`<id>-<slug>.md`, for example `T04-project-workspace.md`. The part before the first `-` must equal the `id` in the frontmatter. Only `*.md` files are read; hidden files (starting with `.`) and folders are ignored.

## Ticket ids

A ticket added by hand (Add ticket, `spool tickets new`) gets the number after the highest of:

- the ticket files in `tickets/`, invalid ones included,
- the `ticket/TNN` tags (one per merged ticket), the repo's own and [the remote's](github.md#tags),
- the ticket ids in the run log.

So a number is never used twice, even after its ticket is deleted or merged, and a gap is never filled. The id is chosen and the file written under an OS lock on `<workspace>/.spoolhq/tickets.lock`, shared by the CLI and the daemon. If another process holds it for 10 seconds, adding fails with "Another SpoolHQ process is adding a ticket; try again".

### Drafts and refs

The planner can draft tickets from a few lines (`spool tickets draft`, the API's [draft job](api.md#drafting-tickets)). Drafts are never files: each has a `ref`, `D1` to `D3`, instead of an id, and a draft's `depends_on` may name existing ticket ids or another draft's ref (`D2` depends on `D1`). Saving them together ([batch](api.md#saving-drafts-together)) gives them the next ids in draft order and rewrites each ref to its ticket's id, so the files only ever hold ticket ids.

## Fields

Unknown keys are errors, so a typo never silently falls back to a default. Values are not converted: `phase: "1"` is a string and fails, and `review_required: yes` is the string `yes` (YAML 1.2), not `true`.

| Key | Required | Default | Rules |
| --- | --- | --- | --- |
| `id` | yes | | `T` followed by 2 or 3 digits (`T04`, `T104`). Must match the file-name prefix. |
| `title` | yes | | Non-empty string. |
| `phase` | yes | | Whole number, 0 or more. |
| `depends_on` | no | `[]` | List of ticket ids. No duplicates, and a ticket cannot depend on itself. |
| `status` | yes | | One of `draft`, `ready`, `running`, `awaiting_approval`, `blocked`, `done`. The planner writes `draft`. |
| `estimate_h` | yes | | Hours: a number above 0 and at most 40. A note for people: it limits nothing. The planner's number is kept between 0.5 and 40. |
| `review_required` | no | `false` | `true` or `false`. |
| `tracker_ref` | no | `null` | The ticket's id in an external tracker, or `null`. |
| `allow_deletions` | no | `[]` | Test files the ticket may delete, as path globs (see [below](#allow_deletions)). Written only when not empty. |
| `inputs` | no | `[]` | Files and folders the ticket reads and no ticket creates (see [below](#inputs)). Written only when not empty. |
| `needs_examples` | no | `null` | One line from the planner: why no concrete value applies, or which values it lacked. The planner always writes this key (empty when it gave no reason). A file without it is exempt from `unanchored_criteria` ([planner](planner.md#approval)). |
| `unanchored_criteria` | no | `false` | Set by the planner and at approval: the ticket has a `needs_examples` key that is empty, and no "Done when" item names a concrete value. Never blocks. |
| `screens` | no | `[]` | Ids of the [UI spec](ui-spec.md)'s screens the ticket builds or changes, each once. Written only when not empty, by the planner or when you [add or edit a ticket](api.md#adding-a-ticket) ([planner](planner.md#screens-and-the-app-shell)). |
| `ui_shell` | no | `false` | `true` for the ticket that builds or changes the app's shell. Written only when true. |
| `feature` | no | `null` | The id of the brief the ticket was planned for: a [feature](#feature-briefs) like `F01`, or a [bug](#bug-reports) like `B01`. Only SpoolHQ writes it, and an edit in the app keeps it. |

### allow_deletions

The [test guard](gates.md#test-guard) blocks a ticket that deletes a test file. A ticket whose scope really removes tests declares them:

```yaml
allow_deletions: [backend/tests/test_items*.py, backend/tests/items/**]
```

A deleted test file matching one of the globs passes the guard, and so does a kept test file matching one that loses tests or gains skip markers; every other deletion is still blocked. Globs are matched against repo paths part by part: `*`, `?` and `[...]` stay within one folder, `**` spans any number of folders. Each glob must:

- contain a `/`: `*`, `**`, `*.py` and `test_*.py` are refused;
- start with a literal folder name, not a wildcard (`**/tests/x.py` is refused);
- be relative, with no empty, `.` or `..` parts and no backslash.

So a glob always names a folder and may only wildcard below it. A refused glob is a `validation_error` on the `allow_deletions` field (`meta.allow_deletions` when editing, `tickets.<n>.allow_deletions` in a batch). A planner draft with a refused glob can't be saved until it's gone; the app never saves it without its globs. A glob that matches no file tracked in the repo is only a warning (the API's `warnings` after a save): the file may not exist yet. The planner's entries are checked while planning, against the files it could see; what still matches nothing is an [`unmatched_deletions`](planner.md#warnings-about-size-deletions-and-commands) warning of the draft plan. Only this field authorises a deletion, a removed test or a skip marker; the ticket's prose never does (a `Done when` item naming the file or test only changes the guard's message), and no setting turns the guard off. In the app, a draft's globs are edited in its form: add, change or remove each entry, with a refused glob's problem shown under it.

Only single files are checked here. Whether every `depends_on` id exists, whether the dependencies form a cycle, and which status changes are allowed are checks on the whole plan: see [scheduler.md](scheduler.md).

### inputs

Repository paths of data files, fixtures, assets or documents that you provide:

```yaml
inputs: [data/runs/run_1.csv, docs/protocol.md, assets/icons]
```

At most 30, each once and at most 500 characters: relative, with `/`, no empty, `.` or `..` part, no wildcard. A folder may be written with a `/` at its end, which is dropped. Leave out what an earlier ticket or the template creates. A ticket [starts only when all of them are committed](run-loop.md#files-a-ticket-reads) on the default branch and not empty; until then the draft plan [names them](planner.md#files-the-user-has-to-provide), and saving the ticket gives a warning. The implementer gets the list as files it reads and never changes.

## Body

Everything after the closing `---` is the body: any markdown you like (scope, notes, links, code). SpoolHQ keeps it as the exact original text.

### Interface

The `## Interface` section names what the ticket adds or changes that can be observed from outside: each HTTP route with its method, path, request fields and response fields, each CLI command with its arguments and output, one per bullet, or `No external interface.` The planner writes it after `## Scope` and decides the names when the spec leaves them open. It is plain body text: the drawer shows it with the scope, and the implementer's context pack and the [acceptance authoring pass](gates.md#acceptance) get it as part of the ticket. A generated ticket (one with a `needs_examples` key) without a non-empty section is reported as `undeclared_interface` in plan review ([planner](planner.md#approval)); it never blocks.

### Done when

The checklist under the `## Done when` heading is read for later steps (the reviewer, the UI) as a list of items with their text and whether they are checked. One function reads it, `parse_done_when`, for the gates, the case-writing step, the reviewer, the resolver, `spool` and the drawer (which gets the items as the API's `done_when`). It never exempts anything from the test guard: declare deletions in [`allow_deletions`](#allow_deletions).

- Items are `- [ ] text` or `- [x] text` (`*` and `+` bullets and a capital `X` work too); nested items count, each as an item of its own.
- An item is every line it spans, as Markdown reads it: the lines indented under it, and unindented ones that carry its paragraph on. It ends at the next item or heading, or at an unindented line after a blank one or one that starts a block (a list, a quote, a rule).
- The heading may be any level and any case (`### Done When`); the section ends at the next heading of the same or a higher level, so sub-headings stay inside it.
- Headings and items inside fenced code blocks are ignored.
- A missing section, or one with no checklist items, is a warning, not an error.
- An item may end, on its first or its last line, with `<!-- check: diff -->` or `<!-- check: gate:<name> -->`, saying how it is proved ([planner](planner.md#each-item-says-how-it-is-checked)). The marker is read as the item's `check` and is not part of its text. An item without one is read as `diff` and reported as unvalidated; a marker with any other value, or naming a gate the project doesn't declare, blocks approval.

## Errors

Every problem is reported at once, one line each, as `tickets/<file>: <field>: <message>`:

| Problem | Message |
| --- | --- |
| Bad id | `tickets/T4-x.md: id: must be T followed by 2 or 3 digits, like T04` |
| Id differs from the file name | `tickets/T04-x.md: id: 'T05' does not match the file name prefix 'T04'` |
| Bad file name | `tickets/notes.md: file name must be <id>-<slug>.md, like T04-project-workspace.md` |
| Missing field | `tickets/T04-x.md: title: field required` |
| Unknown key | `tickets/T04-x.md: stauts: unknown key (did you mean 'status'?)` |
| Unknown status | `tickets/T04-x.md: status: must be one of draft, ready, running, awaiting_approval, blocked, done` |
| Self-dependency | `tickets/T04-x.md: depends_on: T04 cannot depend on itself` |
| Duplicate dependency | `tickets/T04-x.md: depends_on: T02 is listed more than once` |
| Dependency not an id | `tickets/T04-x.md: depends_on: 't2' is not a ticket id (must be T followed by 2 or 3 digits, like T04)` |
| Repeated screen | `tickets/T04-x.md: screens: 'demands' is listed more than once` |
| Over-broad deletion glob | `tickets/T04-x.md: allow_deletions: '*.py' has no directory: name the folder, like backend/tests/*.py` |
| Estimate out of range | `tickets/T04-x.md: estimate_h: must be greater than 0` (or `must be at most 40`) |
| Wrong type | `tickets/T04-x.md: phase: input should be a valid integer` |
| No frontmatter | `tickets/T04-x.md: line 1: the file must start with a '---' line opening the frontmatter` |
| Frontmatter not closed | `tickets/T04-x.md: the frontmatter is not closed: add a '---' line after it` |
| YAML syntax error | `tickets/T04-x.md: line 4, column 6: expected ',' or ']', but got ':'` |
| Not UTF-8 | `tickets/T04-x.md: not UTF-8 text (invalid byte at offset 22)` |

YAML line numbers count from the top of the file, so line 1 is the opening `---`.

## Round-trip guarantee

Reading a ticket and saving it unchanged writes the same bytes. When SpoolHQ changes a ticket (for example its `status`):

- Only the lines of the frontmatter keys whose value changed are rewritten. Every other line keeps its comments, order, quoting and spacing; a changed value keeps the quote style it had, a block or flow list keeps its layout, and a comment at the end of the key's line stays. Comments inside a changed multi-line value (between list items) are not kept.
- A key that was not in the file is added at the end of the frontmatter.
- The body is written back exactly as it was read.
- Line endings (LF or CRLF), a missing or present final newline, a UTF-8 byte-order mark and all non-ASCII text are kept.
- Saves are atomic (temp file and rename), so a crash never leaves a half-written file.

If a frontmatter cannot be updated line by line (it is written as one `{...}` flow mapping, say), SpoolHQ re-renders the whole frontmatter with ruamel.yaml instead; comments are kept, but spacing may change.

## Feature briefs

A brief says what you want of one [feature](planner.md#planning-one-feature). It is a file `features/<id>-<slug>.md` in the plan's folder, for example `features/F01-loan-reminders.md`:

```markdown
---
id: F01
title: Loan reminders
created: 2027-01-02
---

A reader gets a reminder two days before a loan ends. It names the book.
```

- `id` is `F` and at least two digits, as in the file name. `title` is one line of at most 80 characters. `created` is a date. Other keys are errors. The text below isn't blank and has at most 20,000 characters.
- A new brief gets the number after the highest in the briefs on the machine, in the repository and in the tickets' `feature`. A gap is never filled.
- **Its state comes from its tickets**: `draft` with none or only drafts, `done` when all are done, else `open`. So every clone shows the same.
- It is a draft on this machine until its plan is approved, and can be edited until then. After that: `F01 is approved. Describe the change as a new feature`. With the plan in the repository the approval's commit takes it to `.spoolhq/features/`. Until then it can also be [discarded](planner.md#discarding-a-feature).
- A damaged brief only fails itself: `spool feature list` names it, and a ticket of it runs without one. Two files with one id both fail. If the repository got another brief with a draft's id, the draft fails and says so. All of these can be discarded by their id. A file whose name holds no valid id is yours to fix or remove.

## Bug reports

A report of a [bug](planner.md#planning-a-bug) is a brief of the second kind: `bugs/<id>-<slug>.md` in the plan's folder, for example `bugs/B01-lost-card.md`. It has the same frontmatter, and its text has fixed sections, which code writes and reads:

```markdown
---
id: B01
title: Lost card
created: 2027-01-02
---

## What happened

A search for card 0042 says that there is no such reader.

## What should have happened

The reader with card 0042 is shown.

## How to get there

Search for 0042.
```

- `id` is `B` and at least two digits. Bugs have their own numbers, so `F01` and `B01` are two briefs.
- The first two sections are needed: `Say what should have happened`. `## How to get there` may be missing. Together the three texts have at most 20,000 characters.
- In a file you write yourself the sections may come in any order. One that is there twice, or text before the first heading, is an error.
- A heading inside a section can't start a new one: when SpoolHQ writes the report, `#` and `##` get two levels deeper. A code block that is left open is closed.
- Everything else is as for a feature: its state, its drafts, damaged files, and approval, which takes it to `.spoolhq/bugs/`.

## A plan in the repository

With [`plan: repository`](project-yaml.md#a-plan-in-the-repository-two-files), approved tickets come from `.spoolhq/tickets/` in the last commit of the default branch, and drafts stay in the workspace's `tickets/`.

- An approved ticket's file has no `status` and no `tracker_ref`. One that has is invalid: `.spoolhq/tickets/T04-x.md: status: belongs only on this machine, not in the repository`. It may not use YAML aliases either.
- Both are kept in `<workspace>/.spoolhq/ticket-state.json`, as `{"tickets": {"T04": {"status": "running", "tracker_ref": "86c1"}}}`. An approved ticket without an entry, or whose entry has no `status`, is `ready`. An entry whose ticket is gone is kept and ignored.
- **The repository says which tickets are done** (`services/tickets/done.py`), so it is the same for everyone who has it, whatever the state file says. A ticket is `done` when one of these is in the history of the default branch, here or on the remote as last fetched:
  - its tag: `ticket/T04`, the repository's own or [the remote's](github.md#tags), points to a commit in that history. A tag on another branch or on a commit that is gone, or a name like `ticket/T04-old`, doesn't count;
  - its progress note: the branch's commit has `docs/progress/T04.md`, or `docs/spoolhq/progress/T04.md` when [SpoolHQ's notes are there](integration.md#notes-files). Your own `docs/progress/` doesn't count.
- `done` is never written to the state file, and an old one there is ignored. When a ticket is delivered its status goes from the file and its tracker reference stays. It can't be set by hand: `T04 is done once its tag or its progress note is in main's history, not before`.
- In a shallow clone git doesn't know the whole history, so an older tag may not count; the notes are enough.
- A damaged state file is an error that names it, and no ticket of the project is listed or started. SpoolHQ never takes it for empty, since blocked and waiting tickets would start again.
- A file in the workspace's `tickets/` can only be a `draft`, and so is every new ticket. An id that is both a draft and approved is an error that names both files. The one exception is a leftover of an approval that was cut short: a draft that equals the approved ticket, apart from `status`, `tracker_ref`, `unanchored_criteria` and line endings. It is ignored, and removed at the next change.
- [Approving the plan](planner.md#approving-a-plan-in-the-repository) commits the drafts and makes them `ready`; a single draft can't be set to `ready`.
- Editing an approved ticket, in the app or with `spool tickets edit`, is one commit, `docs: edit T04`, also while another ticket runs. A ticket that runs or waits for approval is locked, as always. A new status or tracker reference goes only to the state file; an edit that changes both commits first.
- Back to `draft` is refused: `T04 is approved and in the repository; edit it instead`.
- [Moving the plan](project-yaml.md#moving-the-plan) takes both fields out of the approved tickets, and puts them back on the way to the machine: `status` behind `depends_on`, `tracker_ref` at the end. A done ticket keeps its tracker reference in the state file.
- What can refuse the commit is in [Changing the plan](project-yaml.md#changing-the-plan).

## Commands

| Command | What it does |
| --- | --- |
| `spool tickets list <project> [--status S] [--phase N]` | Table of id, status, phase, title, dependencies and estimate, sorted by id. Invalid files are listed at the end with their errors, and the command then exits 1. |
| `spool tickets show <project> <id>` | The frontmatter fields, the Done-when checklist, [what happened to it](run-loop.md#what-happened-to-a-ticket) in one line per entry, and the body. Warnings go to stderr. |
| `spool tickets new <project> --title … --done-when … [--done-when …] [--depends-on T02,T03] [--estimate 2] [--phase 4] [--review-required] [--screen ID …] [--ui-shell] [--input PATH …] [--scope-file FILE]` | Adds a ticket with the next id and prints its file (see [Ticket ids](#ticket-ids)). Each `--done-when` is one checklist item. The scope is read from `--scope-file` or, when piped, from stdin, never through a shell. `ready`, or `draft` while a draft plan waits. Same service and checks as the app's Add ticket ([API](api.md#adding-a-ticket)). |
| `spool tickets draft <project> [REQUEST] [--save]` | Drafts one to three tickets from the request (or stdin) with the planner and prints them with their problems as markdown. `--save` saves them together with the next ids, only when no draft has a problem (else it exits 1 and says why). Needs the daemon. |
| `spool tickets edit <project> <id>` | Opens the file in your editor, then checks it. |
| `spool tickets set-status <project> <id> <status>` | Changes the status if the [transition table](scheduler.md#status-transitions) allows it; only the `status` line changes. |

These read the files directly; the daemon does not need to be running, except for `draft`.

## Editing

`spool tickets edit` opens the ticket in `$VISUAL`, or `$EDITOR` if `VISUAL` is not set, or `nano` (`notepad` on Windows) if neither is. The setting may include arguments, such as `code --wait`. It is split like a shell would split words (`shlex`; on Windows backslashes in paths are kept) and run as an argument list, never through a shell, so `;`, `&&` or `$VAR` in it have no special meaning.

Before the editor opens, the file is copied to a hidden backup, `tickets/.<file>.bak`. When the editor exits, the file is checked again:

- **Valid**: the backup is deleted and any warnings are shown.
- **Invalid**: the errors are printed and you are asked whether to reopen the editor. Answer `n` (or press Ctrl-C) to restore the previous version from the backup.

An invalid ticket can be opened with `edit` too, to fix it.

An approved ticket [in the repository](#a-plan-in-the-repository) is edited in a temporary copy outside the repository, and saving commits it. If the result is invalid or can't be committed, the copy stays and the message says where: `Nothing changed in the repository. Your edit is in <path>`. It has no `status` and `tracker_ref`, and adding one makes it invalid.
