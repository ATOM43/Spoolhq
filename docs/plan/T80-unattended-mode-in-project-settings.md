### T80 · Unattended mode in project settings

Turn unattended mode, its waivers and its budgets on and off from the project's Settings tab. *Depends on: T47, T76 · 2.5 h*

- A second section in the project Settings tab, after Agents: the `run.unattended` toggle, one checkbox per rule `run.unattended_allow` accepts, and `run.budget_tokens` and `run.budget_minutes`.
- The toggle and every waiver are labelled with what they do in plain words, not their internal names; turning a waiver on takes a confirm naming the rule and what waiving it means.
- When any waivers are set, the section header says how many and which.
- With the toggle off, the waivers and budgets are disabled, look it and say why on hover and on keyboard focus.
- Saves through the existing settings route with its ETag, so a 412 shows the "Changed on disk · Reload · Keep mine" bar and a 422 shows next to its field. An empty budget means no ceiling.
- The budget help says the ceiling stops new work rather than spend, and applies only to an unattended `run all`.
- Home's project card shows an unattended project as a badge beside its status chip, outside the status set.
- Loading, empty and error states for the section.

Done when:

- [ ] The Settings tab has an unattended section with the toggle, one checkbox per valid waivable rule and both budgets, saving through the ETag route
- [ ] With the toggle off, every dependent control is disabled, looks disabled, and states its reason on hover and on focus
- [ ] Each waiver takes a confirm naming the rule and its consequence
- [ ] The header summarises which waivers are set whenever any are
- [ ] The budget help text says the ceiling stops new work rather than spend, and applies to a full unattended run
- [ ] A 412 shows the Reload / Keep mine bar; a 422 shows at its field
- [ ] Home badges an unattended project without altering the status set
- [ ] Empty, loading and error states render
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

The project Settings tab has a second section, **Unattended mode** (`features/unattended-settings`), after Agents: a toggle labelled "Merge without asking me, and keep going past blocked tickets", one checkbox per rule `run.unattended_allow` accepts (`protected_paths`, `new_dependencies`, `needs_human`, `unanchored_criteria`, each in plain words), and the token and minute ceilings. Waiving a check takes a confirm naming it and its consequence; the section header lists the waivers whenever any are set. With the toggle off the waivers and ceilings are disabled, muted, and give the reason on hover, on keyboard focus and as their accessible description. The ceiling help says each covers a whole unattended Run all, is checked before each attempt and so stops new work, not spend; empty means no ceiling and removes the key. Both sections save together through the ETag route, so T47's 412 bar and 422 placement apply unchanged. A Vitest reads `UnattendedRule` from `run_settings.py`, so the app's list can't drift from the daemon's. `ProjectSummary` gains `unattended`, and Home's card shows an amber "Unattended" badge beside its status chip, outside the status set. No design PNG covers the Settings tab; the layout follows T47's Agents section. Decisions 543–545.
