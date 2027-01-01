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

- [ ] A test that passes without the fix is sent back
- [ ] One that fails before and passes after goes on
- [ ] What can't be decided goes to the reviewer with the output, and never blocks by itself
- [ ] The main checkout, the ticket's worktree and their data stay untouched
- [ ] Tickets that are no bugs work as before, prompts included
- [ ] The real bug is fixed and merged, and its test fails on the old code
- [ ] `just lint` and `just test` pass locally, and the work is pushed
