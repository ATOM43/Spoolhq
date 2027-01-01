### T174 · The audit: secrets in git's history

Find a secret that was deleted but is still in the history. *Depends on: T151 · 1.5 h*

Left out of T151 because of its size.

- A part `history` after `secrets`: the lines that past commits added, newest first, with the same scan. At most 60 seconds and 20,000 commits; the report says where it stopped, also for a shallow clone.
- A finding for each secret that isn't in the code any more: file, pattern and the newest commit that added it, never the value. Its weight is between a failing test and "no tests".
- Of a merge only the lines count that none of its parents has. Binary files and allowed secrets are left out.
- When the part stopped early, a finding of the audit before that it didn't see is "not looked at", not gone.
- Left out of T173 for the same reason: the agent that reads also says of each uncertain secret (`maybe_secret`) whether it looks `real`, `made_up` or `unsure`. The report shows it, and it changes no weight.

Done when:

- [ ] A deleted secret is found with its commit, and one that only moved isn't
- [ ] Merges, a root commit, binary files, a deleted file and both limits are tested
- [ ] No secret's value is kept or shown anywhere
