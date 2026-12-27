### T133 · A git repository made by an agent never runs code

A repository that an agent or a check makes inside the worktree brings its own git config, and SpoolHQ's next git command there would run programs from it outside the sandbox. *Depends on: T132 · 2 h*

- Before an agent starts, every `.git` entry below the worktree's root is listed, without following links, and stored with the attempt.
- SpoolHQ looks again, without git, after the agent, after the gates, and before a paused, crashed or unblocked run goes on. A new entry is removed, only that entry; its files stay and are committed.
- A submodule or package that was there before blocks the ticket when its `.git` file or config changed; so does an entry that can't be read or removed. No git command runs there and the resolver isn't asked.
- SpoolHQ's own `git status` and `git diff` in a worktree pass `--ignore-submodules=dirty`.
- The implementer's prompt says to make test repositories in the temp folder.
- Out of scope: the backends' sandbox settings.

Done when:

- [x] A git repository made by an agent or by a gate never runs code through SpoolHQ's git
- [x] Its files are kept and committed, and the run goes on by itself
- [x] Untouched submodules work as before, changed ones block the ticket
- [x] The check also runs after a pause, a crash and an unblock
- [x] `just lint` and `just test` pass locally, and the work is pushed

## Progress

**The check.** `services/git/nested.py` finds, compares and removes the entries; `services/runloop/gitlink.py` calls it after everything that runs project code and before a run goes on, also in the integration and its recovery after a crash. The list is a new column on the attempt (schema 17), taken once per run, before its first agent.

**What the user sees.** A `git` line in the run log and a warning on the attempt in the Run tab and in `spool runs`, both naming the entry.

**The attack.** `git status`, `git diff` and a second `git add -A` ran the script before. `tests/services/runloop/test_nested_repos.py` runs it through whole attempts: filters, `core.fsmonitor`, `ignore = none`, a `.git` file, a link, and repositories made by gates.

Decision 874.
