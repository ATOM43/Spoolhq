### T33 · Home and project panel polish

Bring Home and the project panel in line with the v0 design. *Depends on: T32 · 2 h*

- Home: full-width top bar (app name, daemon status, **Settings**, **+ New project**); Needs-you cards with status chip, project, ticket, reason, age and one action; 320 px project cards with template badge, progress, "13 of 18 done · 12 h left", status as icon + label, last activity and total usage.
- No "Unknown" status: Running / Paused · usage limit / Needs you (n) / Idle / No spec yet / No plan yet / Plan in draft / All done / Settings invalid. The daemon reports a `project.yaml` validation error (file, field, message), last activity and total usage per project instead of failing.
- Project panel: full width, compact header (breadcrumb, repo path with copy, branch, remote), a guidance line by project state, underlined tabs with counts, a red bar for invalid settings with **Reload**.
- Disabled controls look disabled and show their reason on hover and keyboard focus (CSP-safe tooltip).
- Spec toolbar: word count and **Import .md**, confirming before replacing a non-empty spec.

Done when:

- [ ] Home and the panel match the design PNGs, with the spec winning where they differ
- [ ] No project shows "Unknown"; an invalid `project.yaml` names the field on Home and in the panel
- [ ] Disabled controls look disabled and show their reason on hover and focus

## Progress

## T33 · Home and project panel polish

- Plan: T33, T34 and T35 added to Phase 4 (34 tickets, 83.5 h); T21 and T23 now depend on T35; critical path T01 → T02 → T04 → T05 → T06 → T13 → T19 → T20 → T32 → T33 → T34 → T35 → T21 → T23 → T26 (35 h).
- Daemon: the project list and detail report an invalid `project.yaml` per project (`settings_error` with file, field, message) instead of failing, plus `draft`, `remaining_h`, `has_spec`, `template`, `run`, `run_step`, `last_activity` and `usage` (tokens and USD summed from the run log, `services/runs/totals.py`). TS client regenerated.
- Home: full-width top bar (SpoolHQ, daemon status, Settings, + New project); Needs-you cards per kind with one action each (Unblock, Review, Review plan, Resume/Discard, Open run), hidden when empty; 320 px project cards with template badge, progress "13 of 18 done · 12 h left", status chip (icon + label, never "Unknown"), last activity and usage; daemon-down layout from the V1 PNG.
- Project panel: full width; breadcrumb, repo path with copy, branch, remote; guidance line by section-8 state or progress with usage; underlined tabs with counts; red invalid-settings bar with Reload; `?tab=` opens a tab; the Spec editor and preview fill the window and scroll on their own.
- Disabled controls: muted look and a CSS-only tooltip on hover and keyboard focus (`ReasonButton`).
- Spec toolbar: word count; Import .md (FileReader, confirm before replacing a non-empty spec).
- Tests: daemon (invalid `project.yaml` listed with its field while others load, usage sums, latest activity and step, `has_spec`, `split_error`), Vitest (every status label and icon, Settings invalid, each Needs-you kind and its action, hidden when empty, guidance per state, tooltip on hover and focus, invalid-settings bar and Reload, Import .md with and without confirmation).
- Docs: `api.md`; DECISIONS 323–329.
