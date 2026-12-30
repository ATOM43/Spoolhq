### T53 · Dogfood run

SpoolHQ builds the dashboard from its spec; the hidden tests decide. *Depends on: T25, T104, T105, T106, T111, T124, T135, T148 · 3 h*

- A fresh project from the fastapi-react template, in its own repo, with only the benchmark's spec and inputs copied in.
- The planner drafts the plan; the user reviews and approves it.
- Run all with the user's chosen backends; the user steps in only for blocked tickets and approvals, each counted.
- Afterwards: an adapter for the new app in the benchmark folder (mapping only, no assertion changes), the scoring script against both apps, and the results numbers in `docs/benchmarks/dashboard.md`.
- Every failure turned into an issue.

Done when:

- [ ] The dashboard is built by SpoolHQ and its own tests pass
- [ ] The hidden suite and the scoring script ran against both apps
- [ ] Results are published in `docs/benchmarks/dashboard.md`
