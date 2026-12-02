### T76 · Unattended mode

Run a whole plan with no human in the loop, without making the loop less safe. *Depends on: T67, T70, T71, T72 · 3.5 h*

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
