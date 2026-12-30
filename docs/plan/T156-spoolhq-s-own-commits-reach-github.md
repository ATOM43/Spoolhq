### T156 · SpoolHQ's own commits reach GitHub

A ticket with acceptance cases is delivered to GitHub without anyone's help. *Depends on: T150 · 2.5 h*

- With `git.remote` set, the files SpoolHQ writes straight to the default branch (acceptance cases, UI spec, images from the Spec tab) are fetched for, built, pushed, and only then is local main moved. A failed push changes nothing on this machine; a moved remote is tried again, at most 3 times.
- Commits made in the checkout (reference images on approval, a chosen template) are pushed before anything after them counts as done, and taken back when the push fails.
- SpoolHQ never pushes the user's own commits, and never tells them from its own by message or author.
- A protected main gets its own message and is a known limit. Always pull request pushes these commits straight to main too, and says so.

Done when:

- [x] With a GitHub remote, a ticket with acceptance cases is delivered without anyone's help
- [x] So are the tickets after an approval with a UI spec, images or a template
- [x] The user's own commits are never pushed
- [x] A failed push leaves this machine as it was
- [x] Projects without a remote work as before
- [x] T151 to T156 are in the plan, with matching totals
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Done on 2026-12-30.

- `services/git/own.py` is the one way in: `catch_up` (guard, fetch, fast-forward; the delivery uses it too), `commit_on` (up to three tries on a fetched main) and `publish` (pushes exactly one commit whose parent the remote has).
- `commit_files` takes the remote and pushes before the local branch moves: acceptance cases, UI spec, images of the Spec tab. Images at approval and a chosen template are committed in the checkout, pushed, and taken back when that fails.
- Cases: a ticket without a case file fetches first. A file pushed before a crash or by another machine is used, and unpushed commits of the user or a missing network are found before an agent runs.
- `publish` also moves SpoolHQ's own ref for the remote's main, and `catch_up` reads local main before it fetches: a delivery and one of these commits at the same time don't take each other for the user's.
- The text of Always pull request says that the plan goes straight to main.
- Without a remote nothing is fetched or pushed. One small difference: when main moves while cases are committed, that is tried again instead of blocking the ticket.

Left as it is: the first commit of a newly created project isn't pushed. A process killed between a commit in the checkout and its push leaves that commit unpushed; the message names it and says how to go on.

For T137: `commit_on` with `commit_files(..., base=base, remote=remote, what="the plan")` commits several files at once, deletions too, and leaves nothing half-written.

Tested with a local bare repository and fakes; nothing was pushed to a real GitHub repository. Decisions 898 and 899.
