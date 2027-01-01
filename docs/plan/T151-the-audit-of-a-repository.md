### T151 · The audit: what code measures

Know what is wrong before changing anything, as far as code can measure it. *Depends on: T141, T164 · 3 h*

- No model is asked. One audit looks at the last commit of the default branch, in a temporary detached worktree. It never looks at the checkout and never changes it.
- Eight parts, in this order: files, secrets, history, import cycles, install, lint, tests, coverage. Each is `measured`, `not_measured` or `failed`, with the reason, and one that fails never stops the others. The commands run as gates do, and only once they are confirmed.
- A finding has an id that stays the same in the next audit, a kind, a weight fixed by its kind, a file and a line or none, and one sentence. A secret's value is never kept, printed or logged. At most 500 are kept.
- The report is `.spoolhq/audit/<number>.json` in the run data, never in the repository. The last 10 are kept. Reading one compares it with the one before: new, gone, left, and not looked at.
- A job in the daemon, recorded as a run of the kind `audit`, with a CLI and an API. What an agent reads is T173, and the app's part is T155.

Done when:

- [ ] Nothing in the repository changes
- [ ] Measured findings are the same in two runs
- [ ] The next audit says what is new, gone and left
- [ ] No secret's value is kept or shown anywhere
- [ ] A part that can't be measured says why and stops nothing
- [ ] `just lint` and `just test` pass locally, and the work is pushed
