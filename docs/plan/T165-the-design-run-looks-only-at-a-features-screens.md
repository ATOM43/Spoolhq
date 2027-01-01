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

- [x] An unchanged screen is byte for byte the same
- [x] A changed screen says what changes
- [x] No ticket is asked for a screen that the feature doesn't touch
- [x] A feature without a screen says why, and gets its plan
- [x] A fresh clone plans a feature like the first machine
- [x] After discarding, `UI.md` is byte for byte what it was before, or the follow-up is filed
- [ ] A small feature costs clearly fewer tokens than a full run, measured once
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- **Started** with the plan in the words of the task, and two leftovers of T166 in a commit of their own: an old ETag is 412, and a feature whose brief was deleted stays listed (decisions 980, 984).
- **New files**: `uispec/merge.py` puts the sections in, `planner/ui_present.py` reads the approved spec and holds which part is the feature's, `planner/ui_changes.py` is the run and the check of its answer, `planner/ui_answer.py` is the part of the check that both runs share, moved out of `ui_spec.py`. The templates `ui_changes.md.j2` and `ui-spec.md.j2` import `ui-common.md.j2`. A test holds the hashes of eight full prompts from before the split.
- **Left out because of its size**: keeping the draft aside and putting it back is [T167](T167-discarding-a-feature-puts-the-ui-draft-back.md). Until then, changes of the user in the draft of another plan stop a feature's design run with a message, unless they were approved.
- **Found on the way**: the committed spec of a first plan would have become invalid as soon as a feature changed one of its screens, because every other `new` screen then needed a way in (decision 986).

**Real runs** on 2027-01-01 with Claude Code, `claude-opus-5-6`, in a clone of this repository at `1dc5d8d` with a short `CONTEXT.md`; only the design run, one attempt each:

| Run | Answer | Time | Weighted tokens | Files read |
| --- | --- | --- | --- | --- |
| 1. Sort the projects on Home, no spec yet, so the full run | 2 screens: Home changed, project existing | 55 s | 68,050 | 20 |
| 2. Archive a project | Home and project changed, 13 assumptions | 95 s | 128,700 | 32 |
| 3. `spool feature list --json` | no screens | 3 s | 11,832 | 0 |
| 4. Run 2 again, after a change of the prompt | the same 2 screens, 7 assumptions | 52 s | 56,292 | 12 |

Run 2 cost more than the full run: the prompt sent the agent to the shared components of each screen, and from there it read hooks and request code. Now the prompt says to open only the files that draw what changes, and to leave how it is built to the builder. Run 4 is 17% below the full run, though its feature is the larger one. The same brief was never run both ways, and this app has only two screens, so the full run is a cheap one here. That is why the box about the cost stays open.

In run 4 the agent left the approved sort button out of Home's new section, because the code doesn't have it ("the code wins"). Run 2 had kept it. In a project an open ticket builds such a screen, and then planning stops; here run 1 was committed without tickets. Sections that the answers left out were byte for byte the same.

Decisions 985–992.
