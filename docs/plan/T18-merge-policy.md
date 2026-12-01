### T18 · Merge policy

Decides which tickets merge directly and which need you. *Depends on: T12, T17 · 1.5 h*

- A ticket goes through a PR when any rule holds: `review_required` set by the planner or user; diff larger than a set number of lines; protected paths touched (for example migrations, CI, auth); reviewer verdict needs\_human.
- Without a GitHub remote, the same rules pause for approval in the app.
- Every decision is logged with the rule that triggered it.

Done when:

- [ ] Tests: each rule on its own sends a ticket to a PR
- [ ] The run log names the rule behind each PR
