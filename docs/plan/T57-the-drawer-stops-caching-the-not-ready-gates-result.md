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
