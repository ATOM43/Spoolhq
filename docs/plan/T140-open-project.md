### T140 · Open project

One entry for new, existing and shared projects: the folder decides what happens next. *Depends on: T138, T139, T157, T159, T160 · 4 h*

- **What a folder is.** `POST /api/repos/inspect` answers for every folder with a `kind`, and changes and runs nothing. In this order: `new` (missing or empty), `project` (SpoolHQ has a project on this very folder, with the names of all of them), `plan` (the checked-out branch has a SpoolHQ plan, with the number of tickets, how many are done, the branch, and why it can't be opened, if so), `code` (any other git repository, as before) and `no_git` (files without a repository, or a repository without a commit). Folders are compared as the same folder on disk. What `safe_path` refuses stays refused, and a subfolder of a repository is answered with the repository's root. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- **Opening a plan.** `POST /api/projects` takes the source `plan`, with only name, folder, remote and ClickUp list; anything else is refused with its field. `spool init` uses the same function. Nothing of the repository runs, and the project then asks to confirm its commands.
- **Where the plan goes.** `plan` is `repository` (the default) or `machine`, also as `spool init --plan`. With `repository` a last step moves the plan with `services/moving` and the commit `docs: add SpoolHQ's plan`. When that can't be done, the project stays with its plan on the machine, and the step is shown as skipped with the reason. Before this step a cancel undoes everything; from its start on it no longer does.
- **The first commit of a new project is pushed** when a remote is set, never forced. The remote is looked at before anything is created: it must be reachable and have no branch. A failed push undoes the creation. An existing repository is pushed only for the plan's own commit.
- **The app.** "Open project" replaces "New project". A folder is chosen first and looked at at once; then comes the form for a new project, for an existing repository or for one with a plan, the project itself, or the git commands to copy. Both creating forms ask "Where the plan is".
- Drafting `CONTEXT.md` from the code is T141, and Graphify is [T162](T162-spoolhq-brings-graphify.md).

Done when:

- [ ] An empty folder, a folder with code, one with a plan and one that is already a project each lead to the right next step
- [ ] A teammate's repository opens in the app, and nothing of it runs before the confirmation
- [ ] A new or opened project has its plan in the repository, unless the user chose the machine or it can't be committed; then the app says why
- [ ] A new project with a remote delivers its first ticket without a push by hand
- [ ] An outage blocks a ticket after 26 failed tries, never because the computer slept
- [ ] `just lint` and `just test` pass locally, and the work is pushed
