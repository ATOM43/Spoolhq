### T165 · The design run looks only at a feature's screens

A small feature shouldn't pay for a UI spec of the whole app. For a feature the agent answers only with what changes, and code puts it into the approved spec. *Depends on: T142 · 3.5 h*

- **What a feature starts from**: the spec on the default branch (`committed_spec`), never `UI.md`. No spec there, or a `spec.md` that can't be used: the full run as today, the second with a note that says why. The user's own changes to the committed files count.
- **What the agent gets**, in a template of its own, `ui_changes.md.j2`, which shares its common rules with the full one: the brief as the task, `CONTEXT.md` in `<product>`; `<present_spec>` with the shared sections in full, every screen with id, route, status and sources, then the screens' texts up to 40,000 characters; `<routes_found>` only with routes that no screen has, as a hint; `<write_again>` with the screens whose committed file can't be used or whose `source` isn't a tracked file any more; `<in_work>` with the screens and the shell that an open approved ticket builds; the reference images that no screen of the present spec uses. The code wins over the present spec. The agent reads the code of the screens that the brief touches, not of all.
- **What it answers**: `<ui_changes>` with whole sections in the format of the UI spec, only those that it adds or changes, or `<no_screens>` with a reason of one line, at most 200 characters. And `<gone>`, a JSON list of ids with a reason, only for screens of `<write_again>` whose sources are all gone.
- **Code puts it together**, a pure function in `services/uispec/` on the sections' exact text. A section replaces the one of its name or id, a new screen goes to the end, everything else stays byte for byte. New assumptions go below the present ones; over the limit the oldest go first, with a note. The result goes through the checks of today, plus: `existing` for a screen that isn't in `<write_again>`, `new` for an id that the spec has, a screen of `<write_again>` that is neither answered nor gone, an unknown id in `<gone>`, both blocks or none. One more attempt with the errors.
- **A screen that is still in work** stops planning before any other check and without a second attempt, with all of them named: "F02 changes the screen 'loans', which T33 still builds. Plan F02 once T33 is done".
- **What counts as work**: only the sections of the answer. The feature's screens and whether the shell is among them go into `ui-spec.json` and `plan.json`. The planner gets the shared sections, those screens in full and every other one as a line. `assign_screens`, `screen_warnings` and the overview look only at them. A plan of the whole product works as today.
- **No screens**: the step is `passed` and says the reason. The planner runs without a UI spec, `plan.json` has no `ui_spec`, and approving commits nothing for the UI.
- **The draft** is `UI.md` as today, and `ui-spec.json` also records the feature and the commit it started from. Planned again, an edited draft of this feature is used as it is, and an unchanged one when nothing it is made from changed. Before the first write for a feature both files are kept aside. Discarding the feature puts them back byte for byte, or removes them when there were none; an edited `UI.md` stays, and the CLI and the route say so. Approving, and a plan of the whole product, remove what was kept aside. When the spec on the default branch changed since the planning, approving stops: "The UI spec changed since F02 was planned. Plan it again".
- **What the user sees**: the step's line, such as "UI spec: 1 screen changed, 1 new, 14 unchanged". Changes since the last spec are listed for the feature's screens only.
- Over about 1,200 changed lines without tests, docs and generated files, keeping the draft aside and putting it back is filed as a ticket of its own.
- Not here: the app (T143).

Done when:

- [ ] An unchanged screen is byte for byte the same
- [ ] A changed screen says what changes
- [ ] No ticket is asked for a screen that the feature doesn't touch
- [ ] A feature without a screen says why, and gets its plan
- [ ] A fresh clone plans a feature like the first machine
- [ ] After discarding, `UI.md` is byte for byte what it was before, or the follow-up is filed
- [ ] A small feature costs clearly fewer tokens than a full run, measured once
- [ ] `just lint` and `just test` pass locally, and the work is pushed
