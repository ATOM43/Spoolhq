### T57 · The drawer stops caching the not-ready gates result

The ticket drawer stops caching a not-ready attempt artifact, so a gate result that arrives after the attempt starts is shown without a reload. *Depends on: — · 2.5 h*

- A not-ready (404 `not_ready`) attempt artifact is a marker of its own with `staleTime: 0`, so it is asked for again; a written report stays cached forever.
- The drawer's checks for the running attempt follow its live events and pass the gates and review stamps, as the run view does, through the `entities/run` public API.
- The gates and review lines tell three states apart: waiting for a running attempt's result, not run for an ended attempt without the step, and the result itself, each as icon + label.
- The planner and draft prompts say a ticket removing a test function from a kept file, or adding a skip marker to one, declares that file in `allow_deletions`.
- One `shared/glob-cases.json` drives both the daemon's and the draft form's glob tests, so a rule changed on one side alone fails.
- T57 is no longer exempt from `check_plan`'s scope-bullets rule; stray lines left in `PROGRESS.md` by T61 are removed.

Done when:

- [ ] A not-ready artifact is refetched instead of cached as empty
- [ ] The drawer shows a failed attempt's gate result without a reload
- [ ] An attempt with no gate step still shows "not run"
- [ ] Loading, empty and error states are all styled, with status as icon + label
- [ ] The planner and draft prompts tell the planner to declare a file whose tests are removed or skipped in place
- [ ] One `shared/glob-cases.json` drives both the daemon and the frontend glob tests, and a rule changed on one side alone fails

## Progress

## T57 · Drawer refetch, planner prompts, and one shared glob fixture

- CI first: main's T62 runs (Lint, Daemon tests, Frontend tests, Package) were green; nothing to fix.
- Plan: T57's entry got its scope bullets at 2.5 h (was 1.5); 61 tickets, 136.5 h; critical path unchanged. `check_plan`'s `NO_SCOPE` exemption is gone; no other ticket lacked scope bullets.
- Desktop: `useArtifact` caches a 404 `not_ready` as a `NOT_READY` marker with `staleTime: 0` and a report with `Infinity`. The drawer's checks for the running attempt read its live events (`useLiveStamps`; the run view's stamp rule moved into `entities/run` as `artifactStamps`), and the gates and review lines say "waiting for the result" (spinner), "not run" once the attempt ended without the step, or the result.
- Planner: both prompts say a ticket removing a test function from a kept file, or adding a skip marker to one, declares that file in `allow_deletions`; snapshot regenerated.
- Glob rules: `shared/glob-cases.json` (17 cases) drives a daemon test against `glob_problem` and a Vitest test against `globProblem`; a deliberately wrong case (`*/x.py` valid) failed both and was removed, and dropping the `.` rule from the form alone failed the frontend test. `daemon.yml` and `frontend.yml` also run on `shared/**`.
- PROGRESS.md: no stray T55 lines were on main at T57's start; T61's archiving was done by hand, not by the notes code.
- Tests: the not-ready answer refetched without a remount, a report never refetched, the stamps; the drawer waiting then showing a result on a new stamp, and "not run" for an ended attempt; `gatesLine`'s three states; the in-file removal draft and both prompts; the shared cases on both sides.
- Docs: `planner.md`, `architecture.md` (CI paths); DECISIONS 501 (amended), 505–506.
