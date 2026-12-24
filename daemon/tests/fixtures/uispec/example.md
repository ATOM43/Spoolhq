# UI spec

## Shell
status: changed
source: frontend/src/app/AppShell.tsx

### Today
Header with the app name, a project selector and an import badge.
Left navigation: Revisions, Compare.

### Change
Left navigation: a new entry, Demands, after Compare.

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
