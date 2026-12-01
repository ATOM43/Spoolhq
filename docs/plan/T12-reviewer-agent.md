### T12 · Reviewer agent

A second opinion that never saw how the code was written. *Depends on: T09, T11 · 2.5 h*

- Fresh context: the ticket, the diff and the gate results, never the implementer's transcript.
- Read-only tools.
- Returns schema-checked JSON: each "Done when" item met or not met with a reason, then approve, changes\_requested or needs\_human.
- An invalid response is retried once, then treated as needs\_human.

Done when:

- [ ] Fake-runner tests cover all three verdicts and an invalid response
- [ ] On a seeded diff that skips one "Done when" item, the reviewer names that item
