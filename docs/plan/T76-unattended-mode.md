### T76 · Unattended mode

Run a whole plan with no human in the loop, without making the loop less safe. *Depends on: T67, T68 · 3.5 h*

- `run.unattended` in `project.yaml`, default false. The config key stays sober even if the mode has a nickname.
- With it on, every pause that exists only to ask a person is granted automatically: the merge policy's approval pause in local mode, and the `review_required` flag the planner or user set. The ticket merges on the same evidence it would have shown a person.
- **Run all stops being a dead end.** Today it halts at the first blocked ticket. In unattended mode a blocked ticket is recorded and the run continues with the next ticket whose dependencies are met, until no ticket is ready. A ticket blocked by an unmet dependency is reported as such, not retried.
- **Six things are never auto-granted**, because they are not human review — they are deterministic policy, and auto-granting them would let an agent widen its own limits:
  - a protected path touched (migrations, CI config, auth);
  - new dependencies added to a manifest or lockfile (T48);
  - a secret-scan hit (T48);
  - a test-guard or acceptance-immutability refusal (T48, T70);
  - a repo-safety refusal or an agent-settings diff (T42);
  - a reviewer verdict of `needs_human`, which is the reviewer saying it cannot judge.

  Each of these blocks its own ticket and the run carries on with the others.
- `run.unattended_allow` is a list naming which of those rules may be auto-granted anyway, default empty. It is per-rule and deliberately awkward: there is no single switch that turns all of them off.
- **A spend ceiling, because nobody is watching.** `run.budget_tokens` and `run.budget_minutes`, per run, default unset. Exceeding either pauses the run — it does not block tickets — and records which ceiling was hit. Dogfood run 2 spent 43 attempts on 11 tickets; unattended mode without a ceiling is how a plan quietly costs ten times its estimate.
- A usage-limit pause still pauses, as T09 decided. That is the provider stopping, not a person.
- An end-of-run summary written to the run record and printed by the CLI: each ticket as merged, blocked or not reached, with the reason, attempts and usage; plus the ceilings and whether either was hit.

Done when:

- [ ] A 3-ticket fixture plan runs start to finish with no input at all, and all three merge
- [ ] A ticket touching a protected path blocks, and the run continues and merges the remaining ready tickets
- [ ] A secret-scan hit never merges, with `run.unattended_allow` empty
- [ ] A rule named in `run.unattended_allow` is auto-granted and the decision is logged with the rule that was waived
- [ ] A run that exceeds `run.budget_tokens` pauses, names the ceiling, and leaves every ticket resumable
- [ ] The end-of-run summary accounts for every ticket in the plan
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows

## Progress

`run.unattended`, `run.unattended_allow`, `run.budget_tokens` and `run.budget_minutes` live in a new `services/projects/run_settings.py` (which kept `model.py` under 500 lines). An unknown `unattended_allow` name fails as `run.unattended_allow[1]: must be one of 'protected_paths', …`. In unattended mode `approval.decide` passes the decision through `policy.waive`: `review_required` and `diff_size` are granted (`by: unattended`), a rule `unattended_allow` names is granted (`by: configuration`), and each grant is in the policy record's `waived` list and printed as a phase line. A ticket with T69's flag gets a new `unanchored_criteria` policy rule, only in unattended mode. A rule that is not granted leaves the ticket in `awaiting_approval`, so `spool run approve` still works. `run all` then carries on past held and blocked tickets (`unattended.carries_on`). `unattended.Session` keeps the budget window. `drive` checks it before every attempt and pauses the run when a ceiling is reached; a resume opens a new window and continues `run all`. When the worker stops, the run's last `run.phase` event is the summary: each plan ticket once, then the ceilings. `spool run all` prints it with no CLI change. `RunLoop.current` moved to `details.current` to keep `loop.py` under 500 lines.

Decisions:
- `diff_size` counts as a person-only pause and is granted. `hold_mode` is not granted: it is an explicit instruction to wait.
- In unattended mode a blocked policy rule holds the ticket in `awaiting_approval` instead of `blocked`, so a person can still approve it. The summary reports it as blocked.
- `secret_scan`, `test_guard` and `repo_safety` are valid `unattended_allow` names but grant nothing. They are gates and guards that send work back or block in every mode, and granting them would mean changing a gate.
- The grant also applies with a GitHub remote: granted rules go direct, and the rules that remain open a pull request.
- Budgets and the summary apply only to an unattended `run all`. `run next` gets the grants but no session. Tokens are weighted tokens. Minutes count working time and leave out paused time. A ceiling triggers when it is reached (`>=`), matching `budget_per_ticket`.
- The session lives in daemon memory. After a daemon restart, `resume` continues the interrupted ticket alone, without unattended continuation. Summaries already written stay in the run log; a shutdown writes none.

### Follow-up · Persist and bound the unattended session

Six corrections, no new features. Decisions 517–521 supersede three of the decisions above.
- `secret_scan`, `test_guard` and `repo_safety` in `run.unattended_allow` now fail validation, naming the field: waiving a gate is a change to the gate, not a run setting.
- The session is stored as JSON on the run it is working on (`runs.unattended`, schema 13), saved before every attempt and when the worker stops. `resume` loads it from a paused or interrupted run, so after a daemon restart an interrupted unattended run resumes as unattended, with its budget tally and `run all` continuation.
- Budgets are cumulative across resumes. Resume re-reads the ceilings: raise one to continue, otherwise it pauses again before any attempt.
- Summary rows carry the ticket's real `status`. `awaiting_approval` says `waits for a person: …`; also fixed: `running` was shown as `not_reached`, `ready` as `not_reached`, `done` as `merged`.
- `run.integration: hold` with unattended mode: a phase line at run start and in the summary (`hold: true`).
- Tests: gate names refused; cumulative token ceiling (no fresh budget, raising continues); restart via `recover_interrupted` then resume runs all remaining tickets with the tally kept (red without persistence); `budget_minutes` pause with paused time excluded (18.0 worked after an hour paused); hold warning.
