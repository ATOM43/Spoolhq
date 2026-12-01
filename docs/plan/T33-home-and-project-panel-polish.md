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
