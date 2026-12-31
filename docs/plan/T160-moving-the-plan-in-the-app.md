### T160 · Moving the plan in the app

The app can do what `spool project move-plan` does. *Depends on: T159 · 2 h*

Split off from T159, which got too big. Both routes are there, `GET` and `POST /api/projects/{name}/plan/move`. ([moving the plan](../project-yaml.md#moving-the-plan))

- In the Settings tab a section "Where the plan is" with the current place and one button.
- The button opens a dialog with the route's question and files. It has a loading state, shows the error and closes with the result. A disabled button says why, with the route's `problem`.
- Into the repository: "SpoolHQ commits the plan to <branch>: <n> tickets, the spec and the shared settings. Everyone who can read the repository can read them. If it is public, that is everyone. If your CI checks or formats every file, exclude .spoolhq/ there." With a remote also: "The commit is pushed to <remote>."
- Back: "SpoolHQ removes .spoolhq/ from <branch>. Your teammates no longer get the plan, and their SpoolHQ asks them to keep a copy."
- A project whose move was cut short and couldn't be finished when the daemon started shows that, with "Move again".
- A project whose plan someone else moved out offers "Keep a copy on this machine" next to its message.

Done when:

- [ ] The question, loading, the error, the result and the disabled button with its reason work in both directions
- [ ] An open move is shown, and "Move again" finishes it
- [ ] A project whose plan is gone gets it back with one button
- [ ] `just lint` and `just test` pass locally, and the work is pushed
