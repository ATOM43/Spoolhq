### T140 · Open project

One entry for new, existing and shared projects: the folder decides what happens next. *Depends on: T138, T139, T157, T159, T160 · 2.5 h*

- **What a folder is.** `POST /api/repos/inspect` answers for every folder with a `kind`, and changes and runs nothing. In this order: `new` (missing or empty), `project` (SpoolHQ has a project on this very folder, with the names of all of them), `plan` (the checked-out branch has a SpoolHQ plan, with the number of tickets, how many are done, the branch, and why it can't be opened, if so), `code` (any other git repository, as before) and `no_git` (files without a repository, or a repository without a commit). Folders are compared as the same folder on disk. What `safe_path` refuses stays refused, and a subfolder of a repository is answered with the repository's root. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- **Opening a plan.** `POST /api/projects` takes the source `plan`, with only name, folder, remote and ClickUp list; anything else is refused with its field. `spool init` uses the same function. Nothing of the repository runs, and the project then asks to confirm its commands.
- **Where the plan goes.** `plan` is `repository` (the default) or `machine`, also as `spool init --plan`. With `repository` a last step moves the plan with `services/moving` and the commit `docs: add SpoolHQ's plan`. When that can't be done, the project stays with its plan on the machine, and the step is shown as skipped with the reason. Before this step a cancel undoes everything; from its start on it no longer does.
- **The first commit of a new project is pushed** when a remote is set, never forced. The remote is looked at before anything is created: it must be reachable and have no branch. A failed push undoes the creation. An existing repository is pushed only for the plan's own commit.
- **The app** became [T163](T163-open-project-in-the-app.md), since this got too big. Until then its dialog keeps the plan on this machine, as before, and says for a folder that isn't plain code why it can't take it.
- Drafting `CONTEXT.md` from the code is T141, and Graphify is [T162](T162-spoolhq-brings-graphify.md).

Done when:

- [x] The daemon says of an empty folder, one with code, one with a plan and one that is already a project what it is, and changes and runs nothing
- [x] A teammate's repository opens through the API and `spool init` alike, and nothing of it runs before the confirmation
- [x] A project made with `spool init` or the API has its plan in the repository, unless the user chose the machine or it can't be committed; then the step says why
- [x] A new project with a remote delivers its first ticket without a push by hand
- [x] An outage blocks a ticket after 26 failed tries, never because the computer slept
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- **What changed.** `services/creation/folder.py` says what a folder is, and `services/git/reading.py` lets git read a repository without starting a program that its config names. `job.py` got the first push, the last step for the plan and the one step that opens a plan. `spool init` runs the same job, so its own code for opening is gone.
- **When a step fails.** Up to and with the first push everything that was made is undone. The last step undoes nothing: the project is complete without it, so the step is `skipped` with its reason.
- **An existing repository behind its remote** is brought up to date first, as every move of a plan does, and then gets the commit. Only one that is ahead, or whose branch is protected, keeps the plan on this machine.
- **A subfolder** is a sixth kind, `inside`, with the repository's folder.
- **Limits.** When the first push fails and GitHub can't be asked whether it arrived, the project is undone, but the commit may be there; the next try then says that the repository has commits. While SpoolHQ only looks, a file with a filter from the repository's own config, such as Git LFS installed for that repository alone, may look changed (`shortcut:` in `reading.py`).
- **Decisions.** 949–954; 953 supersedes 922.
