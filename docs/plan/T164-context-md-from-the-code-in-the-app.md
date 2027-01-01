### T164 · CONTEXT.md from the code, in the app

The Spec tab offers the draft that T141 built for the daemon and the CLI. *Depends on: T141 · 2.5 h*

- **The offer.** An empty Spec tab of an existing project says "SpoolHQ can describe what this project does today, from its code. Nothing in it is run or changed." and has "Describe it from the code", which says that it uses the planner's model, and "Write it myself".
- **While it works**: the steps (getting Graphify, mapping the code, reading the project), the time and "Cancel". The editor is locked and says why. The job is found again after the app was closed.
- **Afterwards** a bar over the editor: "Drafted from the code. Read it, correct it, then confirm." with "Confirm" and "Draft again", which asks first when the text was changed. Below it "Couldn't be confirmed in the code", with claim, source and reason, until the text is confirmed. The job's notes are shown too, also that the user's own text stayed.
- **What was shortened.** When the text was shortened to fit, the bar says so and names the features that lost details, so that the user can add them back before confirming. The daemon doesn't report this yet: the job's notes and `spool context draft` get it too.
- **Confirm** says "SpoolHQ commits CONTEXT.md to <branch>", with a remote "and pushes it", and "In a public repository everyone can read it." A text the user wrote in such a project is confirmed the same way.
- **After an error**: the reason, "Try again" and "Write it myself".
- Everything comes from `GET …/context` ([API](../api.md#drafting-contextmd-from-the-code)). The claims are untrusted text. The development fake runner gets an answer for the description.

Done when:

- [ ] Each of these states has a test, with the keyboard and the focus
- [ ] The app shows every step, and finds a job again that it didn't start
- [ ] A shortened draft names the features that lost details, in the app and in the CLI; one that fits says nothing
- [ ] Nothing is committed before the user has seen where the text goes
- [ ] `just lint` and `just test` pass locally, and the work is pushed
