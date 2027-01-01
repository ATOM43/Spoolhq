### T146 · A bug ticket proves the bug

A bug's ticket names its report (`feature: B01`), and the planner asks for a test that fails on today's code. Nothing checks that. This ticket adds a gate that runs the ticket's tests on the code without the fix. *Depends on: T145 · 4 h*

- **The gate** is `bug_proof`, "Bug proof" in the app, for a ticket whose brief is a bug. A setup ticket, a feature's ticket and any other don't have it in their list at all. It runs on an attempt after the built-in gates, and only when install, lint and test passed on the branch; otherwise it is skipped. It doesn't run again at the merge, also when main moved. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- **What it does.** It takes the branch's changed files that count as tests by `gates.test_paths`: added, changed, and renamed ones at their new path. Files of the plan, acceptance cases and lockfiles never count. It makes a temporary detached worktree of the merge base, under the project's worktrees folder, with a name that the clean-up at the start removes after a crash, on the code of `checks_worktree`. It writes those files there as they are in the branch's last commit, never through a link and never outside the worktree. It runs the install command, then the test command, each as the gates do: the same sandbox, environment, timeouts, cap, redaction and cancelling. It removes the worktree, whatever happened. The user's checkout, the ticket's worktree, its index and the branch stay byte for byte the same.
- **What comes out**, each with a one-line reason:

  | On the code without the fix | Status |
  | --- | --- |
  | The test command passes | `failed` |
  | It fails and names at least one test | `passed` |
  | It fails and names none, or only whole files | `not_checked` |
  | It times out | `not_checked` |
  | Install fails, or a program can't start | `not_checked` |
  | No test file is changed | `not_checked` |
  | The only tests changed are Rust tests in files that hold other code too | `not_checked` |

  A name that is only the path of a file (a test file that can't be loaded) counts as a whole file. A sandbox that breaks is handled as in the other gates. `not_checked` never stops a ticket by itself: it is the reviewer's to judge.
- **After `failed`** the attempt goes back to the implementer with the failure class `bug_proof`: the tests that it changed pass on the code without the fix; write one that does what the report says and expects what should happen; use only what the code had before the fix. It counts as a retry like any other gate.
- **Used again.** The result is kept with the run, with the merge base, the hash of the files that were put there and the two commands. While all are the same, the next attempt takes it and says so. A result of an aborted run is never kept.
- **The implementer's prompt**, only for a bug's ticket: write the test first; SpoolHQ runs it on the code without the fix, and it must fail there; so it uses only what was there before. When no test can show the bug, say why in the run note.
- **The reviewer's prompt**, only for a bug's ticket, has a block `<bug_proof>` with the status, the reason, the names of the tests and at most 4,000 characters of the trimmed output. It is data. With `passed`, the test has to fail because of the bug in the report and not for a name, file or package that only the fix brings; otherwise the item that asks for the test is `not_met`. With `not_checked`, the reviewer judges from the test and the old code whether it would fail without the fix. Without a test, the ticket or the run note has to say why none can show the bug, and that has to be true for this code. A test that was left out before and runs again counts as one. When no item asks for a test, this belongs to the first item.
- **Where it is seen**: `gates.json`, the Run tab, the ticket's drawer, `spool runs show` and a pull request's text, each where the other gates are.
- **Left over from T145**, in its own commit: in the dialog for a bug, "One bug per report." stands under the kind at the top, not under the last field.

Done when:

- [x] A test that passes without the fix is sent back
- [x] One that fails before and passes after goes on
- [x] What can't be decided goes to the reviewer with the output, and never blocks by itself
- [x] The main checkout, the ticket's worktree and their data stay untouched
- [x] Tickets that are no bugs work as before, prompts included
- [x] The real bug is fixed and merged, and its test fails on the old code
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

A bug's ticket has the gate `bug_proof`: its changed test files run on the code without the fix, where at least one test has to fail.

- **The gate** is `services/runloop/bug_proof.py`, called at the end of `run_gates` in `quality.py`. It shares `services/git/detached.py` with the check of a project's commands. Git writes the files into the old code, and install and test run through the gates' own `run_gates`. `gates.json` keeps the result with what it depends on.
- **The gates package** got the shape of the result, the names of tests (Jest's too, for this gate alone) and a way to cancel.
- **The prompts** have their parts only for a bug's ticket. For any other ticket they are byte for byte as before.
- **Seen** in the Run tab, the drawer, a pull request's text and `spool runs show`, which has a section "Bug proof:".
- **Redaction** of a found high-entropy value now also reaches the logs in an attempt's subfolders.

**A real run** on 2027-01-01 with Claude Code, `claude-opus-5-6`, in a scratch package for a library's loans. The fine for a late loan has no upper limit at the desk and in the reminder letter. The ticket was merged on its first attempt. The three commands took 20, 12 and 45 s:

| Step | Time | Weighted tokens |
| --- | --- | --- |
| Plan | 20 s | not recorded |
| Approve, with the acceptance cases | 12 s | not recorded |
| Implement, with the first download of the code map's program | 28 s | 27,159 |
| Gates | 0.6 s, of which the bug proof 0.34 s | none |
| Review | 13 s | 31,508 |
| Merge | 0.06 s | none |

The fix computes the fine in one place for both. The gate said `4 tests fail without the fix`, with `assert 2250 == 1000` in its output. The reviewer on the item that asks for the test: "The uncapped calculation gives 90 * 25 = 2250, so it fails on the wrong value without the fix." Checked by hand on the old commit: the same 4 tests fail there, and all 7 pass after the merge. Nothing was changed after it, so there was no second run.

Not done:

- No real run in which the gate sends a ticket back or can't decide. Tests with real small repositories cover both, without a model.
- The Run tab and the drawer were checked by tests, not looked at in a window.
- The Rust checks and tests were skipped, since no Rust file changed.
- Whether the tests that were red on Windows are green there shows in the next nightly run.

Decisions 1048–1057.
