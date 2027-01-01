# SpoolHQ — Screen Design Prompt, v0 (minimal)

Paste this prompt into a design tool or a coding agent to produce the first desktop UI. It pairs with `task.md` (what the product does) and Phase 4 of the ticket plan (T19–T23 and T32).

This is the **minimal** version: 2 screens, 1 drawer, 4 dialogs and 2 global elements. The full 16-screen design lives in `screens-prompt.md` and is the v0.2 target. Section 10 maps every full-version screen to where it lives in v0, so nothing from the full design is lost, only folded in or deferred.

---

## Your task

Design the minimal desktop UI for **SpoolHQ** (CLI `spool`): an app that turns a written spec into a ticket plan, then has one coding agent implement the tickets in order, checking, reviewing and merging each into git.

v0 runs **one agent at a time**. Every function must be reachable from the two screens below. Every screen, tab and dialog must have its empty, loading and error states designed. The user must never hit a dead end, a blank page, or a button that does nothing.

Design at **1440 × 900**, light theme first, then dark. The window minimum is **1100 × 700**; layouts must hold at that size without horizontal scrolling.

---

## 1. Product in one paragraph

A user creates a **project** (from a template or an existing git repo), writes a **spec**, and asks the **planner** agent to draft **tickets**. The user reviews and approves the plan. The app then runs the **implementer** agent on each ready ticket: it writes code in a git worktree, runs **gates** (install, lint, test), and sends the diff to a **reviewer** agent. Passing tickets merge into main automatically. Tickets flagged by the **merge policy** wait for the user's approval, on GitHub or in the app. Tickets the agent cannot finish become **blocked** until the user adds a note and retries. The agent is either a coding CLI the user is already logged into (Claude Code, Codex) or an API key. Runs continue when the window is closed; reopening the app shows where things stand.

---

## 2. Inventory

| Kind | Name | Purpose |
| --- | --- | --- |
| Screen | **V1 · Home** | All projects, what needs the user, create a project |
| Screen | **V2 · Project panel** | One project: header with run controls, tabs **Spec · Tickets · Run** |
| Drawer | **Ticket drawer** | One ticket: details, attempts, and every per-ticket action |
| Dialog | **D1 · Open project** | Open or create a project |
| Dialog | **D2 · Settings** | Agent backends, keys and tokens; opens on first run |
| Dialog | **D3 · Note to agent** | Shared by Unblock and Request changes |
| Dialog | **D4 · Confirm** | One confirm pattern for approve plan, cancel run, approve and merge, delete project |
| Global | **G1 · Daemon banner** | Shown when the background daemon is unreachable |
| Global | **G2 · Toasts and OS notifications** | Confirmations, errors, and alerts when the user is away |

---

## 3. Design principles

1. **Always show where the agent is.** The project header and the Home card show the running ticket and step at a glance.
2. **What needs me comes first.** Blocked tickets, approvals and draft plans appear at the top of Home and as OS notifications.
3. **Nothing is a dead end.** Every empty state names the next step and has a button for it. Every disabled control has a tooltip saying why and what to do.
4. **Irreversible steps need a click.** Approving a plan, merging, cancelling a run and deleting a project always go through D4.
5. **Trace everything.** Every ticket id is clickable and opens the drawer; every run links to its ticket, and every ticket to its runs, commits and PR.
6. **Calm and dense.** A developer tool: neutral surfaces, one accent colour, compact but readable.

---

## 4. Visual system

- **Stack:** React, Tailwind, shadcn/ui, Lucide icons. Use the tokens in `desktop/src/shared/styles/tokens.css`.
- **Type:** Inter for UI (13–14 px body, 12 px secondary, 18–20 px titles); JetBrains Mono for code, logs, ids, branches and commands.
- **Colour:** neutral greys, one accent (blue) for primary actions and the running state; semantic colours only for status.
- **Spacing:** 4 px grid, 16 px panel padding. **Corners:** 8 px cards, 6 px inputs and buttons.
- **Status is never colour alone** — always icon + label:

| Status | Icon | Colour | Label |
| --- | --- | --- | --- |
| draft | dashed circle | grey | Draft |
| ready | circle | neutral | Ready |
| running | spinning ring | accent blue | Running |
| paused | pause circle | amber | Paused |
| awaiting_approval | eye | amber | Needs approval |
| blocked | octagon | red | Blocked |
| done | check circle | green | Done |

- Ticket ids (`T04`) are monospace chips, always clickable.
- **Usage, not just cost:** API-key backends report cost in USD with two decimals (`$0.84`); subscription backends report tokens (`182k tokens`). Show whichever the backend reports; a project mixing both shows both (`$0.84 · 182k tokens`).
- Durations as `3m 12s`; relative times with the absolute time on hover.

---

## 5. Layout

No sidebar in v0. Home is the starting point; a project opens full width with a back link to Home.

    V1 · HOME
    ┌──────────────────────────────────────────────────────────────────────┐
    │ SpoolHQ                                   [Settings] [Open project] │
    ├──────────────────────────────────────────────────────────────────────┤
    │ NEEDS YOU (only when not empty)                                      │
    │ ┌──────────────┐ ┌──────────────┐ ┌──────────────┐                   │
    │ │ T09 blocked  │ │ T12 approval │ │ Plan ready   │                   │
    │ └──────────────┘ └──────────────┘ └──────────────┘                   │
    │ PROJECTS                                                             │
    │ ┌──────────────────────┐ ┌──────────────────────┐                    │
    │ │ sim-dashboard        │ │ spoolhq              │                    │
    │ │ ▓▓▓▓▓▓░░░ 14 of 26   │ │ ▓░░░░░░░░ 2 of 26    │                    │
    │ │ Running T15 · Gates  │ │ Idle                 │                    │
    │ └──────────────────────┘ └──────────────────────┘                    │
    └──────────────────────────────────────────────────────────────────────┘

    V2 · PROJECT PANEL
    ┌──────────────────────────────────────────────────────────────────────┐
    │ ← Home   sim-dashboard   ~/code/sim-dash · main · GitHub ↗            │
    │ 14 of 26 done · 31 h left · 1.2M tokens  [Pause] [Cancel] Running T15 │
    │ Spec   Tickets (26)   Run ●                                          │
    ├──────────────────────────────────────────────────────────┬───────────┤
    │                                                          │ TICKET    │
    │  TAB CONTENT                                             │ DRAWER    │
    │                                                          │ 520 px    │
    │                                                          │ (overlay) │
    └──────────────────────────────────────────────────────────┴───────────┘

---

## 6. Screens

### V1 · Home
**Purpose:** see all projects and what needs attention; create a project.
**Top bar:** app name left; **Settings** (opens D2) and primary **Open project** (opens D1) right.
**Needs you** (shown only when there is something): up to 6 cards across all projects. Each card: type icon and label, project, ticket chip and title, one-line reason ("Gates failed 3 times", "Diff 612 lines exceeds 400", "Planner finished: 24 tickets", "Usage limit · resumes 14:30"), age, and one action:
- Blocked → **Unblock** → opens V2 Tickets tab with that ticket's drawer open.
- Needs approval → **Review** → V2 Tickets tab, drawer open on the approval section.
- Plan ready → **Review plan** → V2 Tickets tab with the draft banner.
- Interrupted run (after a crash) → **Resume** / **Discard**.
- Paused by a usage limit → **Open run** (shows the reset time; resumes by itself).
**Projects:** cards 320 px wide in a grid. Each card: name, template badge, progress bar with "14 of 26 done", status line (Running T15 · Gates / Paused · usage limit / Needs you (2) / Idle / Plan in draft / No spec yet / All done), last activity, total usage. Card click → V2 (opens on the tab that matches the project's state, see section 8). Card menu: Open folder, Open on GitHub, Delete project (D4, type name to confirm; removes the workspace only, never the repo).
**States:**
- No projects: centred block — "No projects yet. A project turns a spec into tickets and code." **Create a project** → D1.
- Loading: card skeletons. Error: inline panel with the message and **Retry**.
- First run with no agent backend ready: D2 opens automatically over Home.

### V2 · Project panel
**Purpose:** everything about one project.

**Header** (two rows, 88 px):
- Row 1: **← Home** · project name · repo path (mono, copy button) · branch · GitHub link if set · tracker link if set.
- Row 2 left: progress line — "14 of 26 done · 31 h left · 1.2M tokens" (or "$12.40 spent" for API backends).
- Row 2 right: run controls that change with state:
  - Plan approved, a ticket is runnable: primary **Run next (T11)**, secondary **Run all**.
  - Running: status "Running T15 · Gates · attempt 2", **Pause**, **Cancel** (D4: "Cancel T15? The worktree is removed and the ticket returns to Ready. Used so far: 84k tokens.").
  - Paused by the user: **Resume**, **Cancel**.
  - Paused by a usage limit: "Paused · usage limit · resumes 14:30", **Cancel**. The ticket is not blocked.
  - Nothing runnable: **Run next** disabled with a tooltip giving the reason — "Write a spec first", "Approve the plan first", "T09 is blocked — open it to unblock", "All tickets done".
- Under the header, as information, when the plan couldn't get into the repository at the start: "The plan is only on this machine: the repository had uncommitted changes." with **Move it into the repository…** and a dismiss button.
- Row 3: tabs **Spec · Tickets (26) · Run**. The Run tab shows a live dot while a run is active. All tabs are always clickable; content that isn't available yet shows a guiding empty state.

#### Spec tab
**Layout:** a toolbar, then a two-pane editor: markdown source left, rendered preview right (toggle: split / source / preview).
**Toolbar:** file path `CONTEXT.md` (mono) · save state as icon + label ("Saved", "Saving…", "Unsaved changes", "Conflict", "Error") · **Import .md** · primary **Generate plan** in a new project, else **New work** (the dialog for a feature: title, what it should do, screenshots, **Plan feature**, **Save for later**).
**Behaviour:** autosave after 1 s idle; Cmd/Ctrl+S saves now. If the file changed on disk (the daemon rejects the save as a conflict), a yellow bar: "CONTEXT.md changed on disk · **Reload** · **Keep mine**". **Keep mine** saves over the new version only after this click. Nothing is overwritten silently.
**Preview:** spec text is untrusted. The preview renders markdown with raw HTML disabled and unsafe links removed.
**States:**
- Empty: faint starter outline (Objective, Background, Requirements, Deliverables) and a hint "Paste an existing task description or start from this outline." **Generate plan** disabled: "Write at least an objective first."
- Planning: **Generate plan** becomes "Planning… **View**" → Tickets tab.
- Planner failed: red bar with the reason, **Retry**, **View log**.

#### Tickets tab
One list that serves as plan review, board and approval queue.
**Toolbar:** search · phase filter · "Show done" toggle · **Add ticket** (one ticket by hand) · primary **New work**, unless the project is new.
**Saved, not planned:** a row per feature brief without tickets: id · title · **Plan** · **Edit** · **Discard**.
**Draft banner** (only while the plan is a draft): "Draft plan · 24 tickets · 61 h · generated 3 min ago". If validation problems exist, they are listed in the banner as links ("Cycle T07 → T09 → T07", "T12 has no 'Done when'") that open the ticket. Primary **Approve plan** (D4), disabled with the problem count while problems exist. **Re-plan** secondary. For a feature it starts with the feature ("F02 · Loan reminders · 3 draft tickets · 9 h") and has **Edit brief** and **Discard**. **Read UI spec** when there is one: the same view in a dialog.
**List:** grouped by status in this order — **Needs approval · Blocked · Running · Ready · Done** (and **Draft** before approval). Groups with no tickets are hidden; Done is collapsed by default. Each row: ticket chip · title · phase tag · dependency chips (met solid, unmet outlined) · estimate · review-required icon · attempts · usage · status badge · for blocked and needs-approval rows, the one-line reason. The first runnable Ready row is marked **Next**.
**Group by** (toolbar, only when a ticket has a feature): **Status** or **Feature**. By feature, a group's line has an arrow, the id (opens the brief), the title, the state as icon and label, and "2 of 5 done"; newest feature first, done ones closed, "Without a feature" last. Inside: drafts, needs approval, blocked, running, ready, done. A group of which everything is hidden stays as a closed line.
Row click → ticket drawer. No drag and drop: status only changes through the run loop or drawer actions, so the list can never show an impossible state.
**States:**
- No spec: "Write a spec first; the planner turns it into tickets." **Open Spec**.
- Spec but no plan: "No plan yet." **Generate plan**. In an existing project: "No tickets yet." **New work**.
- Planning: a panel above the list, which stays complete and usable. One line while there are tickets, "Planning · Drafting tickets · 4:12" with **Details** and **Cancel planning** (D4); open, and alone, while there are none. Open it shows the steps (icon + label, name, time), the last five actions of the agent and, once written, the UI spec: assumptions first, then the screens. No transcript. Approve plan and Re-plan are disabled: "Planner is running".
- Planner failed: the panel with the reason, **Retry**, **Dismiss**.
- Filters with no results: "No tickets match." **Clear filters**.

#### Run tab
**With an active run:**
- **Header:** ticket chip + title (click → drawer) · "Attempt 2 of 4" · backend used (e.g. "Claude Code") · step indicator **Worktree → Implement → Gates → Review → Policy → Integrate** (done steps checked, current pulsing, a failed step red) · elapsed · usage.
- **Left 60% — Transcript:** streaming agent messages; tool calls as collapsible rows (tool, file or command, duration); denied commands shown as a red row "Denied by policy"; file edits expand to a mini diff; auto-scroll with a "Jump to latest" pill when the user scrolls up. Agent text is untrusted and never rendered as HTML.
- **Right 40% — sub-tabs:** **Gates** (each command pass/fail with duration; expand for trimmed output, first failure highlighted) · **Review** (each "Done when" item met / not met with the reviewer's reason, overall verdict) · **Diff** (file list with change counts, unified diff).
- **Run end:** a result panel replaces the step indicator — "Merged as a1b2c3d · next: T16 started" (**View T16**), "Blocked: gates failed 3 times" (**Unblock** → drawer), "Needs approval: diff 612 lines" (**Review** → drawer), or "Paused: usage limit · resumes 14:30".
**With no active run:** a short summary of the last run and **Run next (T11)** (or the disabled reason), then **Past runs**: table of ticket, attempt, outcome, duration, usage, finished. Row → the same run layout in replay mode, with a grey banner "Viewing attempt 2 · finished 14:02 · Blocked" and no controls. Past runs load their events only when opened.
**States:** no runs yet → "No runs yet. Approve the plan, then press Run next." with a button to the Tickets tab; long transcripts are virtualised.

---

## 7. Ticket drawer
**Placement:** 520 px from the right, over the tab content; Esc or ✕ closes; opens from any ticket chip, list row, Home card or run result. URL keeps `?ticket=T04` so reload restores it.
**Header:** ticket chip · title (editable when allowed) · status badge · one primary action by status:

| Status | Primary action | Leads to |
| --- | --- | --- |
| Draft / Ready, dependencies met | **Run this ticket** | Run tab, live |
| Ready, dependencies unmet | Disabled: "Waits for T02, T03" (chips clickable) | — |
| Running | **Open run** | Run tab |
| Blocked | **Unblock** | D3, then Run tab with the new attempt |
| Needs approval, GitHub mode | **Open PR #42 ↗** | GitHub; drawer polls and updates |
| Needs approval, local mode | **Approve and merge** (D4) + **Request changes** (D3) | Merge result in the drawer / new attempt in Run tab |
| Done | **View commit** | Commit on GitHub, or sha copied in local mode |

**Sections** (one scrolling column):
1. **Why it needs you** (only when blocked or needs approval): blocked reason with a link to the failing attempt; or the merge-policy rules that fired as chips ("Diff 612 lines > 400", "Touches migrations/", "Marked review-required", "Reviewer: needs human"). In GitHub mode, the PR state ("open · checks passing · checked 20 s ago · Refresh"); when merged on GitHub: "Merged on GitHub · main updated".
2. **Scope** — markdown, rendered with raw HTML disabled.
3. **Done when** — checklist with the latest review result per item (met / not met / not reviewed yet).
4. **Dependencies** — depends on and blocks, as chips with status.
5. **Details** — phase, estimate vs actual time, review required (toggle), tracker task link.
6. **Attempts** — number, start, duration, outcome, usage, backend; row → Run tab replay.
7. **Git** — branch, commits, tag, PR.
**Editing:** title, scope, "Done when", dependencies, estimate and review required are editable when Draft, Ready or Blocked; locked with a short note while Running or Needs approval. A conflicting on-disk change shows "Changed on disk · **Reload** · **Keep mine**".
**States:** loading skeleton; ticket no longer exists → "This ticket no longer exists." **Close**.

---

## 8. Project state → what V2 shows

Opening a project lands on the tab in the last column. Design every row for the header and all three tabs.

| Project state | Header run control | Spec | Tickets | Run | Opens on |
| --- | --- | --- | --- | --- | --- |
| No spec | Disabled: "Write a spec first" | Starter outline | "Write a spec first" → Spec | "No runs yet" | Spec |
| Spec, no plan | Disabled: "Generate a plan first" | Editor + Generate plan | "No plan yet" + Generate plan | "No runs yet" | Spec |
| Planning | As without it; with no ticket that could run, disabled: "Planner is running" | Editor, "Planning… View" | Planning panel + list | As without it | As without it; Tickets when nothing runs |
| Plan in draft | Disabled: "Approve the plan first" | Editor + Generate plan (disabled) or New work | Draft banner + list | "No runs yet" | Tickets |
| Approved, idle | **Run next (T11)** / **Run all** | Editor + New work | List | Last run + past runs | Tickets |
| Running | Pause / Cancel | Editor | List, live row | Live run | Run |
| Paused by user | Resume / Cancel | Editor | List | Paused run | Run |
| Paused, usage limit | "Resumes 14:30" / Cancel | Editor | List | Paused run with reset time | Run |
| Needs you | Run next if another ticket is runnable, else disabled with reason | Editor | Needs approval / Blocked groups on top | Past runs | Tickets |
| All done | Disabled: "All tickets done" | Editor + New work | All in Done (expanded) | Past runs | Tickets |

---

## 9. Dialogs and global elements

**D1 · Open project** (560 px):
- First a folder with **Browse…**, and **Start a new project** below it. The folder decides the next step ([T163](plan/T163-open-project-in-the-app.md)); **Back** returns here.
- New project: segmented control **Template / Empty repo**.
- Template: pick from installed templates (cards); the bundled `fastapi-react` is always present.
- Existing repo: shows git status and branch. A folder without a commit gets the git commands to copy and **Check again**.
- Where the plan is: **In the repository** (default) or **Only on this machine**.
- Name (with slug preview) and workspace location.
- Stack commands `install`, `lint`, `test` — pre-filled from the template or detected from the repo; each with **Test** showing pass/fail and output. For a template, the commands can only be tested once the project is generated, so they appear as a second step after creation.
- Optional, collapsed under "More": GitHub remote and merge preset (**Direct unless risky** default, **Always pull request**, **Always direct**), ClickUp list.
- **Create** runs a visible checklist (create workspace → generate template → check commands → initial commit). Any failure expands with the error and log, rolls back, and offers **Fix** (returns to the field) or **Cancel**. Success → V2 Spec tab with a toast "Project created — write your spec next".

**D2 · Settings** (560 px, tabs):
- **Agents:** each detected coding CLI (Claude Code, Codex) with version and login status ("Logged in", "Not logged in — run `claude` in a terminal to log in", "Not installed"), plus the Claude Agent SDK, which needs an API key. Graphify, which SpoolHQ brings itself: ready / is downloaded when it is first needed / not available on this system. Which backend each project uses is set in `project.yaml` in v0.
- **Accounts:** Anthropic API key (optional; only needed for the Agent SDK backend), GitHub token, ClickUp token. Each is write-only: status "Set (keychain)", "Set (env)" or "Not set", with **Replace** and **Remove**. The value is never shown again after saving. "Stored in your system keychain."
- **General:** projects folder, theme (system / light / dark), OS notifications on/off per event (blocked, needs approval, plan ready, all done), "Keep running when the window is closed" (default on).
- **About:** version, daemon status and logs folder (**Open**), link to the repository.
- **First run:** opens on Agents when no backend is ready. It can be closed once at least one backend is ready (a logged-in CLI, or a saved API key); until then the close button is disabled with "Set up an agent first: log in to a coding CLI or add an API key".
- Project-level settings are not in v0's UI: the drawer and D1 cover the common ones, and `project.yaml` is edited directly. When the daemon reports an invalid `project.yaml`, V2 shows a red bar naming the field and the file path, with **Open file** and **Reload**.

**D3 · Note to agent** (480 px): title "Unblock T09" or "Request changes on T12"; summary of the last failure or the review state; a required note field; for Unblock, a "Reset retry count" toggle (default on). **Start new attempt** → Run tab.

**D4 · Confirm** (440 px): one pattern for every irreversible step. Title states the action, body states the consequence in one or two lines (with usage or counts where relevant), buttons **Cancel** and the action named as a verb ("Approve 24 tickets", "Cancel run", "Merge into main", "Delete workspace"). Delete also asks to type the project name.

**G1 · Daemon banner:** when the daemon stops responding, an amber bar under the top bar on both screens: "Lost connection to the daemon · retrying in 5 s · **Retry now** · **Open logs**". Data stays visible but dimmed; action buttons are disabled with "Waiting for daemon". If the daemon cannot be started at launch, Home shows the error in place of the projects, with **Retry**, **Open logs** and the copyable command `spool serve`. On reconnect: green "Reconnected" for 3 s, data refreshes. If a run was interrupted, a Needs-you card offers **Resume** / **Discard**.

**G2 · Toasts and OS notifications:** toasts top-right for confirmations and non-blocking errors (with **Details**). OS notifications, when enabled, for blocked, needs approval, plan ready, usage-limit pause, and all done; clicking one opens V2 on the right tab with the right drawer open.

---

## 10. Where the full design's screens live in v0

| Full design (`screens-prompt.md`) | In v0 |
| --- | --- |
| S1 Launch | G1 startup error on Home |
| S2 Onboarding | D2 opening on first run |
| S3 Home | V1 |
| S4 Inbox | Needs-you cards on V1 |
| S5 New project wizard | D1 |
| S6 Project overview | V2 header progress line and run controls |
| S7 Spec | V2 Spec tab |
| S8 Plan review | Draft banner + list in the Tickets tab, edits in the drawer (no graph view) |
| S9 Ticket board | Tickets tab grouped by status |
| S10 Ticket detail | Ticket drawer |
| S11 Run console | V2 Run tab (no Context sub-tab) |
| S12 Approval review | "Why it needs you" section and actions in the drawer |
| S13 History | Deferred: past runs in the Run tab, git log, CLI |
| S14 Project settings | Deferred: edit `project.yaml`, validated with an error bar |
| S15 Templates | Deferred: template picker in D1, management via CLI |
| S16 App settings | D2 |
| Global run bar | Deferred: header status and Home card cover one agent at a time |
| Command palette | Deferred |

---

## 11. Key flows (connected frame sequences)

**F1 · First project, happy path**
App start → Home with D2 on top → Claude Code shows "Logged in" ✓ → close D2 → Home empty → **Create a project** → D1 with template → checklist green → V2 Spec tab (starter outline) → paste spec → **Generate plan** → Tickets tab skeleton + live log → draft banner with one problem → click problem → drawer → fix → **Approve plan** → D4 → list of Ready tickets → **Run all** → Run tab live → T01 merged, T02 starts → close window → reopen → Home card "Running T05 · Implement" → click → V2 opens on Run tab.

**F2 · Ticket blocks, user unblocks**
Run tab: Gates red, attempt 2 starts → attempt 4 fails → result panel "Blocked" → OS notification → Home Needs-you card → **Unblock** → V2 Tickets with drawer open → **Unblock** → D3 note → **Start new attempt** → Run tab → merged.

**F3 · Approval on GitHub**
Run tab: Policy step → "Needs approval: touches migrations/" → **Review** → drawer with PR card → **Open PR #42 ↗** → merged on GitHub → drawer shows "Merged on GitHub · main updated" → next ticket already running.

**F4 · Local approval with changes requested**
Drawer in local mode → **Request changes** → D3 → Run tab new attempt → back to drawer → **Approve and merge** → D4 → "Merged as a1b2c3d".

**F5 · Daemon drops**
Either screen → G1 banner, actions disabled → reconnect → refresh → if a run was killed, Needs-you card **Resume**.

**F6 · Usage limit**
Run tab: implementer hits the subscription limit → result panel "Paused: usage limit · resumes 14:30" → OS notification → Home card "Paused · usage limit" → at 14:30 the run resumes by itself → Run tab live again. The ticket is never marked blocked.

---

## 12. Continuity checklist

- [ ] Every screen, tab, drawer state and dialog above can be reached by a visible control, and left by one.
- [ ] Every button leads to a screen, tab, dialog or visible in-place result defined in this prompt.
- [ ] Every row of the state table (section 8) is designed for the header and all three tabs.
- [ ] Every tab, list and drawer section has its loading, empty and error state.
- [ ] Every disabled control has a tooltip with the reason and the next step.
- [ ] Every item needing the user appears on Home and as an OS notification, and its action lands on the drawer for that ticket.
- [ ] Every ticket id opens the drawer; every run and commit links back to its ticket.
- [ ] No status is shown by colour alone.
- [ ] Usage shows tokens for subscription backends and USD for API backends.
- [ ] Spec, ticket and agent text never renders as raw HTML.
- [ ] Every irreversible action goes through D4 and states its consequence.
- [ ] Layouts work at 1100 × 700 and in dark theme.

---

## 13. What to deliver

1. A flow diagram connecting V1, V2's three tabs, the drawer and D1–D4.
2. V1 in its main, empty, loading and daemon-error states, and with Needs-you cards.
3. V2 for every project state in section 8 (header + the tab it opens on), plus the other two tabs in at least the Approved and Running states.
4. The ticket drawer for each status in the table in section 7.
5. D1 (including the create checklist and a failure), D2 (first-run state), D3 and D4.
6. Flows F1–F6 as connected frame sequences.
7. A component sheet: header with every run-control state, status badges, ticket row variants, ticket chip, step indicator, draft banner with problems, Needs-you card types, empty-state block, toast, G1 banner, dialog shell, form field with validation.
8. Dark versions of V1, V2 Tickets and V2 Run.
