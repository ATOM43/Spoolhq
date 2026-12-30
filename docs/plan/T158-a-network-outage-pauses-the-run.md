### T158 · A network outage pauses the run

A night without internet costs time and no tickets. *Depends on: T138 · 2 h*

- When a fetch or push fails for lack of network, before a start, for the acceptance cases or at a merge, the run pauses and tries again by itself after 1, 5 and 15 minutes, then every 30 minutes, for at most 12 hours. Then the ticket is blocked with git's error.
- No permission, a protected branch and a guarded remote are not an outage; they block as today. Code decides by git's exit and by trying to reach the host, never by reading a translated message.

Done when:

- [ ] An unattended run survives an outage before the start and at the merge, and uses no attempt
- [ ] A restart during the pause keeps it
- [ ] Resume tries at once
- [ ] `just lint` and `just test` pass locally, and the work is pushed
