# The UI spec

One Markdown file that describes the UI of a whole plan. Every ticket runs in a fresh agent session, so without it each UI ticket guesses what the app looks like. With it, a UI ticket gets the shared rules plus its own screens, and nothing else.

The [design run](planner.md#the-design-run) writes the file before the planner starts, as `UI.md` in the project's workspace (next to `CONTEXT.md`, not in the repository). You can edit it in the app (the Spec tab's **UI** part) or in any editor: SpoolHQ then checks and uses it, and never overwrites it. (Once it is approved, a feature's run may replace it. [Discarding](planner.md#discarding-a-feature) that feature puts it back.) The app shows it read-only while planning runs and once the plan is approved: from then on the agents read the committed files, so a change needs a new plan. Approving the plan commits it to the repository, as [several files](#the-committed-files). The planner gets it and names in each ticket the [screens it builds](planner.md#screens-and-the-app-shell); its implementer and its reviewer get [those screens](#what-a-ticket-gets). The code that reads the format is `services/uispec/`.

## Example

```markdown
# UI spec

## Shell
status: changed
source: frontend/src/app/AppShell.tsx

### Today
Header with the library's name, a branch selector and a search field.
Left navigation: Loans, Readers.

### Change
Left navigation: a new entry, Reminders, after Readers.

## Tokens
Spacing in steps of 4 px. Text 14 px. Red only for overdue loans.

## Components
Button, Field, Panel, DataTable, DueBadge, MonthCalendar.

## Flows
Overdue loan -> Send reminder -> Reminders. A reminder links back to its loan.

## Assumptions
- Only one branch is open at a time.

## Screen: loans
route: /loans
status: changed
source: frontend/src/pages/loans/ui/LoansPage.tsx
reference: docs/ui/references/loans.png (current)

### Today
A table of loans with their due dates.

### Change
An overdue loan gets a Send reminder button.

## Screen: readers
route: /readers
status: existing
source: frontend/src/pages/readers/ui/ReadersPage.tsx
reference: none

## Screen: reminders
route: /reminders
status: new
from: loans
reference: docs/ui/references/reminders.png (target)

A DataTable of reminders: book, reader, date sent, state. The empty state says how to send one.
```

A task without a UI has only this, and nothing else:

```markdown
# UI spec

## No UI
The task is a command-line tool.
```

## Sections

A section starts at a line `## <name>` outside a fenced code block and runs to the next one. `###` and deeper headings belong to the section's text. As in Markdown, up to three spaces may stand before a heading or a fence.

| Section | Rules |
| --- | --- |
| `Shell` | Required, with the [fields of the shell](#fields-of-the-shell) |
| `Tokens`, `Components`, `Flows` | A note when missing |
| `Assumptions` | Optional |
| `Screen: <id>` | One per screen. The id is lower-case letters, digits and hyphens, doesn't start with a hyphen, has at most 40 characters and is unique |
| `No UI` | The reason why the task has no UI; can't stand next to any other section |

Names are matched without regard to case, and each section stands at most once. Any other `##` section is an error. Only a title (`# UI spec`) belongs before the first section: no ticket gets any other text there.

## Fields of the shell

`status` and `source`, written like a screen's fields and with the same rules for paths. No other field is allowed there.

| `status` | `source` | Text |
| --- | --- | --- |
| `existing` | at least one | what is there today |
| `changed` | at least one | `### Today` and `### Change`, both filled |
| `new` | not allowed | required |

`status` is required and stands once.

## Fields of a screen

`key: value` lines directly under the heading, up to the first blank line. Keys are matched without regard to case.

| Field | How often | Value |
| --- | --- | --- |
| `route` | once | a path starting with `/` without spaces (`/projects/:id`), or `none` for a dialog or a desktop view |
| `status` | once | `existing`, `changed` or `new` |
| `reference` | once or more | a repo-relative path, optionally followed by ` (current)` or ` (target)`; or `none`, alone |
| `from` | any number, see below | the id of another screen, which leads to this one |
| `source` | any number | a repo-relative source file |

Paths use `/`, are not absolute, and have no `..`, no backslash and no control or invisible characters.

| Status | `source` | Reference mark | Text |
| --- | --- | --- | --- |
| `existing` | at least one | `(current)` required | optional |
| `changed` | at least one | `(current)` or `(target)` required | `### Today` and `### Change`, both filled |
| `new` | not allowed | none or `(target)`; none means target | required |

`reference: none` needs no mark, whatever the status.

If the file has an `existing` or `changed` screen, every `new` screen must be reachable from one of them by following `from` lines, directly or through other new screens. In a file where every screen is new, `from` is optional.

## Limits

Counted in characters, with the headings; a Windows line ending counts as one.

- All shared sections together (or `No UI`): 6,000
- Each screen: 5,000
- Screens: 60

In a field block longer than its section may be, unknown fields and lines that aren't fields are listed only up to that limit; the section is too long anyway.

## Problems

All problems of a file are reported at once, sorted by line. An error means there is no spec; a note doesn't stop anything. A message says where, what is wrong and what is allowed, and shortens each value it quotes to 80 characters:

```text
screen 'reminders', line 41: status must be existing, changed or new, not 'planned'
```

| Code | Level | Meaning |
| --- | --- | --- |
| `unclosed-fence` | error | A code fence is never closed |
| `unknown-section` | error | A `##` section with another name |
| `duplicate-section` | error | A shared section or `No UI` stands twice |
| `missing-shell` | error | There is no `Shell` |
| `empty-shell` | error | `Shell` is empty, or an existing or new one has no text after its fields |
| `shared-too-long` | error | The shared sections are over the limit; the line is the section that crosses it |
| `empty-no-ui` | error | `No UI` gives no reason |
| `no-ui-not-alone` | error | `No UI` stands next to another section |
| `bad-screen-id` | error | A screen's id breaks the rules |
| `duplicate-screen` | error | Two screens have the same id |
| `too-many-screens` | error | More screens than the limit |
| `screen-too-long` | error | A screen is over the limit |
| `not-a-field` | error | A line right under the heading isn't `key: value`; text starts after a blank line |
| `unknown-field` | error | A key that isn't in the table |
| `duplicate-field` | error | `route` or `status` stands twice (in the shell: `status`) |
| `missing-field` | error | `route`, `status` or `reference` is missing (in the shell: `status`) |
| `bad-route` | error | `route` is neither a path nor `none` |
| `bad-status` | error | `status` has another value |
| `bad-reference` | error | `reference: none` has a mark or stands next to another reference |
| `bad-mark` | error | The mark doesn't fit the status |
| `bad-path` | error | A `reference` or `source` path is empty or breaks the rules |
| `bad-from` | error | `from` names this screen or one that isn't in the file |
| `missing-source` | error | An existing or changed screen or shell has no `source` |
| `unexpected-source` | error | A new screen or shell has a `source` |
| `missing-text` | error | A new screen has no text, or a changed screen or shell no filled `### Today` or `### Change` |
| `missing-image` | error | A reference file doesn't exist; the message names a file that differs only in case |
| `not-reachable` | error | No existing or changed screen leads to a new one, though the file has some |
| `missing-source-file` | error | A `source` is not a tracked file of the repository, or is a link; the message names a file that differs only in case |
| `missing-section` | note | `Tokens`, `Components` or `Flows` is missing |
| `same-route` | note | Two screens have the same route |
| `stray-text` | note | There is text before the first section other than the title |
| `no-reference` | note | A screen has `reference: none` |
| `unused-image` | note | No screen uses an image |
| `route-not-found` | note | The last fixed part of an existing or changed screen's route is in no UI file's path or text |

`missing-image`, `no-reference` and `unused-image` come from `check_references(spec, images)`, which compares a parsed spec with the images that exist. In a feature's draft an image that is [named for another feature](planner.md#the-design-run) isn't reported as unused. Images of [a bug](planner.md#planning-a-bug), `B01-…`, aren't part of any draft: only that bug's planner gets them. `missing-source-file` comes from `check_sources(spec, files)`, with the repository's tracked files. `route-not-found` comes from `check_routes(spec, found)`: `route_parts(spec)` gives the part to look for (`runs` for `/projects/:id/runs`; none for `/` and a route of parameters only), and the caller searches. The rest come from `parse_ui_spec(text, reachable)`, where `reachable` are the ids of the new screens that need a way in, by default all. For [a feature](planner.md#the-design-run-for-a-feature) these are the screens that it adds, and for the committed files none: what is approved is there or gets built.

`compare_specs(last, new, files, explained)` lists what changed from one spec to the next ([the design run](planner.md#the-design-run) shows it). These are changes, not problems, and they have no code.

## The committed files

[Approving a plan](planner.md#approving-a-plan-with-a-ui) commits the spec to the default branch, always as several files:

- `docs/ui/spec.md`: the shared sections, exactly as in `UI.md`, then `## Screens` with one line per screen: its id with a link, its route and its status.
- `docs/ui/screens/<id>.md`: that screen's section, exactly as in `UI.md`.

Line endings are always LF. Each file starts with this line:

```markdown
<!-- SpoolHQ writes this file. To change it, generate and approve a new plan. -->
```

A file with this first line is SpoolHQ's: a later approval replaces it, or deletes it when its screen is no longer in the spec. A file without it is yours. When yours stands where one of the spec's files goes, the plan can't be approved, and the problem names it.

**A finished screen keeps its description.** An `existing` screen needs no text. When it already has a file of SpoolHQ's, that file gets the new heading and fields and always keeps the text it has, also when the new spec has another one. Without such a file the new spec's text is used. The result has to be a valid spec again; if a kept text makes a screen too long, say, the plan can't be approved until you fix its file.

**A feature changes only its own files.** Its [design run](planner.md#the-design-run-for-a-feature) starts from these files, and `merge_spec(present, answer)` puts its sections in. A file whose sections say the same stays as it is (`keep_unchanged`), with your own changes in it.

`split_spec(spec, before)` makes the files from a spec and the ones SpoolHQ committed before; `join_spec(files)` puts them back together as the text of one spec, which `parse_ui_spec` reads.

## What a ticket gets

| The ticket has | Its implementer and its reviewer get |
| --- | --- |
| `screens` | The shared sections and those screens |
| only `ui_shell: true` | The shared sections |
| neither | Nothing |

They get it from the files on the default branch, joined and parsed again, together with a list of the other open tickets that name one of the same screens ([context](context.md#the-ui-spec), [review](review.md#the-ui-spec)). There is nothing when `docs/ui/spec.md` is missing or isn't SpoolHQ's, or with `context.ui_spec: false`.

A screen's id is what tickets name in their `screens`. The planner sets them for a plan; for a single ticket you do, in the app's **Screens** field or with `spool tickets new --screen <id> --ui-shell`, or the planner does when it [drafts one](planner.md#drafting-tickets).

`ui_screens()` (`services/planner/ui_screens.py`) says which screens a ticket may name. While a draft plan made with a UI spec waits for approval, those of `UI.md`; otherwise those of the committed files on the default branch, never of a worktree. Every status counts, `existing` too. A screen whose file is broken is left out alone. There are none when the UI spec is turned off, missing or can't be read. Any other id is refused when a ticket is added or its screens change.

Rename or remove a screen after planning, and a ticket that still names it blocks the plan's approval.

`select(spec, screen_ids)` returns the shared sections and then the chosen screens, each in the file's order and character for character. (If the file's last line has no line ending and another section follows it in the selection, one is added.) Without ids it returns an empty string; an unknown id raises `UnknownScreenError`, which lists the known ones. `shared_text(spec)` returns only the shared sections.

## Markers

Two plain HTML attributes connect a page to its screen here, in every stack: `data-shell` on the root element of the app shell, and `data-screen="<id>"` on the root element of a screen's content, with the id of its `## Screen: <id>` section. The [`ui_shell` gate](gates.md#pages-and-the-app-shell) looks for them on every page that has to be there, which it learns from the screens' `status` and `route`, the shell's `status` and the tickets that name them.

In a project with a UI spec and a smoke command that runs, the implementer's prompt says where they go and lists the ids of its screens, and the reviewer's says that they are never outside the scope. Any other project's prompts don't mention them.
