### T126 · Three blocks no agent could solve

Three tickets of real unattended runs blocked although nothing was wrong with the work. *Depends on: T97, T120 · 4 h*

- A dependency on another package, crate or workspace member of the same repository needs no version and no approval; everything from outside is checked as before.
- A manifest problem that stops the install before the implementer goes to the agent, with the user's note, instead of ending the attempt.
- An attempt in which no agent started uses no retry, is never compared by the no-progress stop, and is shown as what it is.
- A ticket whose own scope replaces a recorded decision can merge: the reviewer names the decision, code checks it, and SpoolHQ marks it as superseded in the merge commit.
- The reviewer and the resolver know which files the implementer can never change.

Done when:

- [ ] A dependency on another part of the same repository needs no version and no approval
- [ ] Everything from outside the repository is checked as strictly as before
- [ ] A problem in a manifest found before the agent starts reaches the agent, with the user's note
- [ ] An attempt without an agent uses no retry and never counts as "no progress"
- [ ] A ticket whose scope replaces a decision can merge, and SpoolHQ marks the decision
- [ ] No reviewer or resolver is told to ask for a change the implementer may never make
- [ ] `just lint` and `just test` pass locally, and the work is pushed
