### T164 · CONTEXT.md from the code, in the app

The Spec tab has the whole way that T141 built for the daemon and the CLI, and nothing that was shortened is lost in silence. *Depends on: T141 · 2.5 h*

- **What was shortened.** In the real runs of T141 the answers had about 22,000 characters, and the text may have 16,000, so code shortened every feature and told nobody. `description_text` also says which features lost a part of their text and which were left out, each with its name and its full `what`; fewer file names alone don't count. It is kept in `describe.json` beside the claims, goes away with the confirmation like them, and is in `ContextView` as `shortened` and `left_out`. `spool context draft` and `show` print them: "Shortened to fit, in full:" and "Left out, in full:". A text that fits says nothing. The job's note about left-out features stays a count.
- **Less to shorten.** The prompt names the whole length: the texts of all features together stay under 9,000 characters, so with 30 features about 250 characters each, and SpoolHQ cuts what is longer. Shortening in code stays as the safety net.
- **The app reads `GET …/context`** with one hook in `entities/project`: every 2 seconds while a job is running, otherwise when the tab opens, the window gets the focus or something changed. When a job ends, the spec and the project are loaded again. A job that the CLI or an earlier window started is shown like its own.
- **The offer**, when `offered` is true, the text is empty and no job is running: "SpoolHQ can describe what this project does today, from its code. Nothing in it is run or changed." "Describe it from the code" has "Uses the planner's model" and its name below, and is disabled with the reason when the planner's agent isn't ready. "Write it myself" closes the offer and puts the cursor into the editor; the offer comes back when the tab is opened again with an empty text.
- **While it works**: the three steps with their state (getting Graphify, mapping the code, reading the project), the time since `started_at`, and "Cancel", which shows "Cancelling…" until the job has ended. The editor is read-only: "SpoolHQ is writing this text". Generate plan and Import are disabled with the same reason.
- **The bar for an unconfirmed text.** After a draft: "Drafted from the code. Read it, correct it, then confirm." A text that the user wrote: "This text isn't confirmed yet. It is only on this machine." (agents do get that one, decision 962) "Confirm" is disabled while the text isn't saved, with the reason. "Draft again" asks first when `edited` is true: "Replace your text with a new draft? Your changes are lost." Below it, each part only when it has entries, closed when it has more than three: "Shortened to fit (4)" with name, full text and "Copy"; "Left out (1)" the same; "Couldn't be confirmed in the code (3)" with claim, source and reason. The job's notes are shown too, also that the user's own text stayed.
- **Confirm.** With `commits_to` a dialog says "SpoolHQ commits CONTEXT.md to <branch>", with `pushes` "and pushes it", and "In a public repository everyone can read it." The button is "Commit", or "Commit and push". Without `commits_to` it confirms at once. It sends the `etag` of the text that the editor shows; a 412 shows the editor's known conflict with "Reload" and "Keep mine". An error stays in the dialog or the bar with the daemon's reason, and can be tried again. On success the toast says "CONTEXT.md is confirmed", and the bar goes away.
- **After a failure or a cancel**: the reason in the bar, "Try again" and "Write it myself". A cancel by the user says "Cancelled, nothing was changed" and shows the offer again.
- **Elsewhere.** A new project, a template project and a confirmed text show none of this. The run history shows a `describe` run with a readable name.
- Claims, features, notes and branch names are untrusted text. What is kept of a shortened text is redacted like the text itself. The development fake runner answers a description, also one that has to be shortened.

Done when:

- [x] An existing project is described, corrected and confirmed in the app, without the command line
- [x] The app shows every step, and finds a job again that it didn't start
- [x] A shortened draft shows the full text of each feature that lost something, in the app and in the CLI; one that fits says nothing
- [x] Nothing is committed before the user has seen where the text goes
- [x] The whole way works with the keyboard alone
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

Built as planned, in the daemon, the CLI and the app.

- **The parser cut too early.** It cut a feature's text at 500 characters before anyone could say what was lost. It now keeps up to 4,000, and only the text is cut. Removing a tag could also join the halves of a secret, so a text is redacted once more at its end.
- **The planner's own readiness** decides over the offer. When only the reviewer's agent isn't ready, a draft can start.
- **The API got more than the lists**: `planner_backend` and `planner_model` for the line below the button, `job.skipped` for a step without a result, and `kind` can be repeated in the run history.
- **Found in the real window and fixed.** After a 412 the focus stayed on the bar instead of going to "Reload" and "Keep mine".
- **Checked by hand** in the real window with the fake runner (`long-description`) and a scratch home, in light and dark: every state, a job started by the CLI, a daemon that stops and comes back, a conflict, and a push that is refused and then works.

One real run with Claude Code on this repository without its documentation, with the code map at its default:

| | Time | Weighted tokens | Features | Answer | All features' texts | Text | Shortened | Left out |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Before (T141) | 151 s | 440,891 | 34 | 22,612 | 8,390 | | | |
| Now | 331 s | 488,127 | 37 | 21,677 | 9,159 | 14,451 | 17 | 0 |

The model kept to the length only roughly: 9,159 characters, and 17 features were longer than 250. They lost 45 to 204 characters each, and all 17 are listed in full. The run before had "Follow-ups", "Project settings" and "Plan check, next ticket and progress" as features of their own. The new text never mentions follow-ups, and the other two only in passing.

- **Limits.** When the text is still too long, its section "How it is built" goes without a word. The header says "No spec yet" while a description is there, and the replay of a description shows the steps of a ticket.
- **Decisions.** 966 and 967.
