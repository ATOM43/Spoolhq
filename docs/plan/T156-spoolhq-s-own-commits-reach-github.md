### T156 · SpoolHQ's own commits reach GitHub

A ticket with acceptance cases is delivered to GitHub without anyone's help. *Depends on: T150 · 2.5 h*

- With `git.remote` set, the files SpoolHQ writes straight to the default branch (acceptance cases, UI spec, images from the Spec tab) are fetched for, built, pushed, and only then is local main moved. A failed push changes nothing on this machine; a moved remote is tried again, at most 3 times.
- Commits made in the checkout (reference images on approval, a chosen template) are pushed before anything after them counts as done, and taken back when the push fails.
- SpoolHQ never pushes the user's own commits, and never tells them from its own by message or author.
- A protected main gets its own message and is a known limit. Always pull request pushes these commits straight to main too, and says so.

Done when:

- [ ] With a GitHub remote, a ticket with acceptance cases is delivered without anyone's help
- [ ] So are the tickets after an approval with a UI spec, images or a template
- [ ] The user's own commits are never pushed
- [ ] A failed push leaves this machine as it was
- [ ] Projects without a remote work as before
- [ ] T151 to T156 are in the plan, with matching totals
- [ ] `just lint` and `just test` pass locally, and the work is pushed
