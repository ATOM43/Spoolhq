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
