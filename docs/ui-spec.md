# The UI spec

One Markdown file that describes the UI of a whole plan. Every ticket runs in a fresh agent session, so without it each UI ticket guesses what the app looks like. With it, a UI ticket gets the shared rules plus its own screens, and nothing else.

The [design run](planner.md#the-design-run) writes the file before the planner starts, as `UI.md` in the project's workspace (next to `CONTEXT.md`, not in the repository). You can edit it by hand: SpoolHQ then checks and uses it, and never overwrites it. The planner gets it; the implementer and the reviewer don't yet. The code that reads the format is `services/uispec/`.

## Example

```markdown
# UI spec

## Shell
Header with the app name, a project selector and an import badge.
Left navigation: Revisions, Compare, Demands (new entry).

## Tokens
Spacing in steps of 4 px. Text 14 px. Red and green only for verdicts.

## Components
Button, Field, Panel, DataTable, VerdictBadge, FrequencyChart.

## Flows
Failed result -> Create demand -> Demands. A demand links back to its origin.

## Assumptions
- Only one project is open at a time.

## Screen: revisions
route: /revisions
status: changed
source: frontend/src/pages/revisions/ui/RevisionsPage.tsx
reference: docs/ui/references/revisions.png (current)

### Today
A table of revisions with their verdicts.

### Change
A failed result gets a Create demand button.

## Screen: compare
route: /compare
status: existing
source: frontend/src/pages/compare/ui/ComparePage.tsx
reference: none

## Screen: demands
route: /demands
status: new
from: revisions
reference: docs/ui/references/demands.png (target)

A DataTable of demands: id, origin, owner, state. The empty state says how to create one.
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
| `Shell` | Required, not empty |
| `Tokens`, `Components`, `Flows` | A note when missing |
| `Assumptions` | Optional |
| `Screen: <id>` | One per screen. The id is lower-case letters, digits and hyphens, doesn't start with a hyphen, has at most 40 characters and is unique |
| `No UI` | The reason why the task has no UI; can't stand next to any other section |

Names are matched without regard to case, and each section stands at most once. Any other `##` section is an error. Only a title (`# UI spec`) belongs before the first section: no ticket gets any other text there.

## Fields of a screen

`key: value` lines directly under the heading, up to the first blank line. Keys are matched without regard to case.

| Field | How often | Value |
| --- | --- | --- |
| `route` | once | a path starting with `/` without spaces (`/projects/:id`), or `none` for a dialog or a desktop view |
| `status` | once | `existing`, `changed` or `new` |
| `reference` | once or more | a repo-relative path, optionally followed by ` (current)` or ` (target)`; or `none`, alone |
| `from` | any number | the id of another screen, which leads to this one |
| `source` | any number | a repo-relative source file |

Paths use `/`, are not absolute, and have no `..`, no backslash and no control or invisible characters.

| Status | `source` | Reference mark | Text |
| --- | --- | --- | --- |
| `existing` | at least one | `(current)` required | optional |
| `changed` | at least one | `(current)` or `(target)` required | `### Today` and `### Change`, both filled |
| `new` | not allowed | none or `(target)`; none means target | required |

`reference: none` needs no mark, whatever the status.

## Limits

Counted in characters, with the headings; a Windows line ending counts as one.

- All shared sections together (or `No UI`): 6,000
- Each screen: 3,000
- Screens: 60

In a field block longer than a whole screen may be, unknown fields and lines that aren't fields are listed only up to that limit; the screen is `screen-too-long` anyway.

## Problems

All problems of a file are reported at once, sorted by line. An error means there is no spec; a note doesn't stop anything. A message says where, what is wrong and what is allowed, and shortens each value it quotes to 80 characters:

```text
screen 'demands', line 41: status must be existing, changed or new, not 'planned'
```

| Code | Level | Meaning |
| --- | --- | --- |
| `unclosed-fence` | error | A code fence is never closed |
| `unknown-section` | error | A `##` section with another name |
| `duplicate-section` | error | A shared section or `No UI` stands twice |
| `missing-shell` | error | There is no `Shell` |
| `empty-shell` | error | `Shell` has no text |
| `shared-too-long` | error | The shared sections are over the limit; the line is the section that crosses it |
| `empty-no-ui` | error | `No UI` gives no reason |
| `no-ui-not-alone` | error | `No UI` stands next to another section |
| `bad-screen-id` | error | A screen's id breaks the rules |
| `duplicate-screen` | error | Two screens have the same id |
| `too-many-screens` | error | More screens than the limit |
| `screen-too-long` | error | A screen is over the limit |
| `not-a-field` | error | A line right under the heading isn't `key: value`; text starts after a blank line |
| `unknown-field` | error | A key that isn't in the table |
| `duplicate-field` | error | `route` or `status` stands twice |
| `missing-field` | error | `route`, `status` or `reference` is missing |
| `bad-route` | error | `route` is neither a path nor `none` |
| `bad-status` | error | `status` has another value |
| `bad-reference` | error | `reference: none` has a mark or stands next to another reference |
| `bad-mark` | error | The mark doesn't fit the status |
| `bad-path` | error | A `reference` or `source` path is empty or breaks the rules |
| `bad-from` | error | `from` names this screen or one that isn't in the file |
| `missing-source` | error | An existing or changed screen has no `source` |
| `unexpected-source` | error | A new screen has a `source` |
| `missing-text` | error | A new screen has no text, or a changed one no filled `### Today` or `### Change` |
| `missing-image` | error | A reference file doesn't exist; the message names a file that differs only in case |
| `missing-section` | note | `Tokens`, `Components` or `Flows` is missing |
| `same-route` | note | Two screens have the same route |
| `stray-text` | note | There is text before the first section other than the title |
| `no-reference` | note | A screen has `reference: none` |
| `unused-image` | note | No screen uses an image |

The last two notes and `missing-image` come from `check_references(spec, images)`, which compares a parsed spec with the images that exist. The rest come from `parse_ui_spec(text)`.

## What a ticket gets

`select(spec, screen_ids)` returns the shared sections and then the chosen screens, each in the file's order and character for character. (If the file's last line has no line ending and another section follows it in the selection, one is added.) Without ids it returns an empty string; an unknown id raises `UnknownScreenError`, which lists the known ones. `shared_text(spec)` returns only the shared sections.
