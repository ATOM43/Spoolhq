### T103 · The design run writes the UI spec draft

A read-only step before the planner writes one UI spec for the whole plan, from the task and the user's screenshots, so the pages fit together. *Depends on: T101, T102 · 4 h*

- The design run: a read-only agent with the reference images, whose output is the UI spec draft (T102's format).
- It runs before the planner, from the app and from the CLI.

Done when:

- [x] The app and the CLI both run it before the planner
- [x] Invalid output is retried once
- [x] "No UI" still plans
- [x] An edited draft is kept
- [x] Unchanged inputs skip the run
- [x] Every image is mapped or flagged
- [x] Assumptions are listed in the draft
- [x] A model that can't read images gives a clear error
- [x] Lint and tests pass, and CI is green on Linux

## Progress

- `services/planner/ui_spec.py` (new): `author_ui_spec` runs the design agent with the planner's read-only policy and the reference images, checks its answer and asks once more. `services/runloop/ui_spec.py` (new): `ensure_ui_spec` decides whether a run is needed, keeps `UI.md` and its record, and is what `PlanJobs` and `spool plan generate` call before `generate_plan`.
- The prompt is `ui-spec.md.j2`. Its format part is copied from [ui-spec.md](../ui-spec.md), and a test in `just lint-daemon` compares the two. The table of problem codes is left out: a retry gets the messages themselves.
- The planner's prompt has an `<ui_spec>` block and three more rules when there is a spec. Without one it is byte for byte as before, compared with the template of the commit before this one.
- The plan banner picked warnings by their code, so it got one line for the new `ui_spec` warning.
- Settled where the ticket was silent: a linked subfolder in the references folder is refused like a linked image; a Read that failed doesn't count as opening an image; "the template's text" among the inputs is both the prompt template and the template description; a draft the user writes during the design run is kept; the hint about image support is added only when a run ends as `error`, not for a usage limit or a timeout.
- The dev fake runner's design run always finds no UI, so a dev project with reference images can't plan with it.
- Real check with Codex CLI 0.179.0 and `gpt-6-luna`, three runs. An app with two images of different screens: both were mapped and the third screen had none, but the first run didn't list the open point and copied actions the task didn't ask for from the images; the prompt got two rules for that before the last run. A command-line tool: `No UI` with a reason. Claude Code and the Agent SDK are not checked with a real model.
- Decisions 759 to 763.
