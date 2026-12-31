### T158 · A network outage pauses the run

A night without internet costs time and no tickets. *Depends on: T138 · 3 h*

- **What pauses.** A failed fetch before a ticket or its acceptance cases, a failed fetch or push at a merge, a failed call to GitHub's API when a pull request is opened, and an agent that loses its provider. All of these pause the run, and it tries again by itself.
- **Is it an outage?** git's exit code is 128 both without a network and for a repository one may not read, so it can't decide. After a failure SpoolHQ sends one HTTPS request without any login, for git to `https://github.com/<owner>/<repo>.git/info/refs?service=git-upload-pack`, for an agent to the host its adapter sends the model's requests to. No answer, a TLS error, a timeout, a 5xx or a 429 is an outage; every other answer means that it can be reached. Then git is tried once more, and only a second failure is a refusal. Error texts are never read for this. An address on this machine is never asked.
- **The pause** is like the one for an overloaded provider: the run is `paused` with a time, the ticket stays `running`, no attempt and no retry is used, no other ticket starts and the resolver isn't asked. The waits are 1, 5 and 15 minutes, then 30 minutes each. After 12 hours in a row the ticket blocks with the original error. The reason says since when and which try: "no connection to github.com since 02:14; try 3".
- **Going on.** Resume tries at once. A scheduled resume that finds no network pauses again. A restart keeps the pause and the count. Approved work goes on at the integration, and acceptance cases that were written but not committed are used in the next try.
- **A push whose answer was lost.** Before a new integration of the same run SpoolHQ looks whether its last commit arrived, and finishes that one instead of merging twice. For a pull request, a branch that is exactly the pushed commit is deleted and pushed anew, never forced.
- **A run that a person starts** without a network is refused at once, and nothing changes. A plain Approve keeps its behaviour.
- No permission, a protected branch, a guarded remote, a rejected push and local commits that the remote lacks are not an outage; they block as today.
- The app and the CLI show the reason, the time of the next try and "Resume now".

Done when:

- [ ] An unattended run survives an outage before a start, for the acceptance cases, at the merge and while an agent works, and uses no attempt
- [ ] A restart during the pause keeps it, and Resume tries at once
- [ ] A missing permission and a protected branch block as today
- [ ] A push whose answer was lost ends as one finished ticket
- [ ] A start by hand without a network changes nothing
- [ ] `just lint` and `just test` pass locally, also with a daemon on port 8765, and the work is pushed
