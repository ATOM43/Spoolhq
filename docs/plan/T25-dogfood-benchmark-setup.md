### T25 · Dogfood benchmark setup

A frozen, hidden benchmark built from the hand-built dashboard, so the dogfood run (T53) is scored by tests SpoolHQ never sees. *Depends on: T16, T18, T21, T40 · 2.5 h*

- A benchmark folder outside SpoolHQ's repo, `~/spoolhq-bench/dashboard/`, its own local git repo with no remote: `spec/` (the task and its inputs, exactly what T53 gives SpoolHQ), `requirements.md` (every requirement with an id, API-checkable or UI-only), `suite/` (hidden behaviour tests), `adapters/reference.py`, its own `pyproject.toml`.
- Hidden pytest behaviour tests that talk to a running app over HTTP through an adapter (start/stop, import, components, results, comparison, import report, demands), never importing app code; a missing operation fails, never skips; each test tagged with its requirement id; the p100 import and comparison timed. UI-only requirements get `suite/ui-checklist.md`.
- The reference adapter maps the operations onto the hand-built app; every test passes on it, or each failure is explained.
- Frozen: committed, with the SHA-256 of `suite/` and `spec/` in `FROZEN.txt` and `check_frozen.py` to prove nothing changed.
- In SpoolHQ's repo only the generic `scripts/bench_score.py` (`just bench-score <app> <adapter> <suite>`: suite pass rate per requirement, the app's lint, tests and coverage, file sizes, and for a SpoolHQ project the run log's process numbers) and the rules in `docs/benchmarks/README.md`.

Done when:

- [ ] Plan.md lists T25 and T53, with consistent table, totals and critical path
- [ ] Every requirement has an id, and every API-checkable one has at least one hidden test
- [ ] The hidden suite passes 100% against the reference, or each failure is explained
- [ ] The scoring script produces a summary for the reference
- [ ] The benchmark is committed in its own repo, frozen with recorded hashes
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
