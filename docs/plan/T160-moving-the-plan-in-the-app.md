### T160 · Moving the plan in the app

The app can do what `spool project move-plan` does. *Depends on: T159 · 2 h*

Split off from T159, which got too big. Both routes are there, `GET` and `POST /api/projects/{name}/plan/move`, but the app uses neither, can't tell that a move was cut short, and knows a plan that is gone only as an error text. ([moving the plan](../project-yaml.md#moving-the-plan))

- **One field in `ProjectDetail`:** `plan`, with `place` (`machine` or `repository`), `open_move` (the direction of a move that isn't finished, else null) and `gone` (true when the plan should be in the repository and the default branch has none). It is there even when the settings don't load. The code decides by the error's type, never by its text. A damaged `move.json` stays an error with its message.
- **A new feature `features/plan-move`** with a hook for the preview, a hook for the move, the section and the dialog. No text of the question is written in the app: it comes from the route.
- **The section "Where the plan is"** in the Settings tab, above "Delete project", also when the settings don't load. It says "On this machine" or "In the repository, in .spoolhq/ on <branch>", with an icon and one sentence about what that means. One button, "Move into the repository…" or "Move to this machine…", is disabled with the route's `problem` as the reason, and with "Checking…" while that loads. If the check fails, it shows the error and "Try again". The check runs when the tab opens and when the project changes, not on a timer.
- **The dialog** asks the route again when it opens and shows the question and the files. More than 10 files are in a list that scrolls. File names are plain text from the repository. While it moves: "Moving the plan…", both buttons are disabled, and Escape doesn't close it. If the user leaves the page, a toast says how it ended. After an error it stays open with the daemon's message, and "Try again" stays possible. On success it closes with a toast, "The plan is in the repository" or "The plan is on this machine", and the project, its tickets, settings, spec and confirmation are loaded again.
- **A move that was cut short:** a warning bar at the top of the project page: "Moving the plan was interrupted. Nothing of this project runs until it is finished." "Move again" sends the open direction at once, without another question. An error shows in the bar. While the bar is there, starting a run is disabled with "Finish moving the plan first", and so is the section's button.
- **A plan that is gone:** the red settings bar says "The plan is no longer in the repository. Someone moved it out." instead of the text with the command, and has a button "Keep a copy on this machine…", which opens the dialog with the direction `machine`. The other settings errors stay as they are.
- The steps of a move in `services/moving/` don't change.

Done when:

- [x] The plan moves both ways in the app, with question, loading, error and result
- [x] A disabled button says why, in the daemon's words
- [x] A move that was cut short is shown, and "Move again" finishes it
- [x] A project whose plan is gone gets it back with one button and one question
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

- **What changed.** `ProjectDetail.plan` (`place`, `open_move`, `gone`) in `api/routers/projects.py`. The new feature `features/plan-move` has the preview, the move, the section and the dialog. `pages/project` has the bar for a move that was cut short, and the red settings bar brings back a plan that is gone.
- **What waits for an open move.** Every control that starts something, because they all asked `useConfirmBlocker` already; it is now `useProjectBlocker` and knows both reasons.
- **The section's check** is refetched with the project, so a run that starts or ends changes the reason. The dialog asks once when it opens, and its question then stays as it was read.
- **Focus.** After Cancel it goes back to the button. After a move the button is another one, so it goes to the section.
- **By hand**, in the real window with a scratch home, project and remote, light and dark: in, a refused push and a second try, back, and a plan that a teammate moved out. For the interrupted move the daemon was killed during the push and the remote's folder renamed. The next start couldn't finish the move and the bar showed. "Move again" first showed git's error, and once the folder was back it finished with one commit, the same on the remote.
- **Left as it is.** While a plan is gone, the header still says "fix project.yaml", and the Settings tab shows the message with the command, as for every settings error.
- **Decision.** 940.
