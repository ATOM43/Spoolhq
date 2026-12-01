### T57 · The drawer stops caching the not-ready gates result

The ticket drawer stops caching a not-ready attempt artifact, so a gate result that arrives after the attempt starts is shown without a reload. *Depends on: — · 1.5 h*

Done when:

- [ ] A not-ready artifact is refetched instead of cached as empty
- [ ] The drawer shows a failed attempt's gate result without a reload
- [ ] An attempt with no gate step still shows "not run"
- [ ] Loading, empty and error states are all styled, with status as icon + label
