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

## Progress

## T25 · Dogfood benchmark setup

- Plan (own commit): T25 is now Dogfood benchmark setup (2.5 h); new T53 · Dogfood run (Phase 5, 3 h, depends on T25); T26 depends on T53; 52 tickets, 115 h; critical path unchanged (48.5 h; T25 → T53 → T26 is 46.5 h).
- CI first: main's latest runs (app launch test) were green; nothing to fix.
- Benchmark (`~/spoolhq-bench/dashboard/`, its own git repo, no remote, not in this repo): `spec/` (the task and `Inputs/` with `p100/`), `requirements.md` (R01–R66: 43 API-checkable, each with a hidden test; 23 UI-only, in `suite/ui-checklist.md`), `suite/` (46 pytest tests over HTTP through `adapter_api.py`), `adapters/reference.py` and `stub.py`, `meta/` checks, `FROZEN.txt` and `check_frozen.py`.
- Against the hand-built reference (run on temporary databases and inputs, its folder unchanged): 46 of 46 passed; p100 import 0.46 s, comparison of all 100 revisions 0.03 s. The stub adapter fails all 46, none skipped or erroring.
- `scripts/bench_score.py` and `just bench-score <app> <adapter> <suite>`: runs on a temporary copy of the app; the suite per requirement and its measurements, `just`/`make` lint and test, optional `--coverage`, SpoolHQ's file-size gate, and with `--project` the run log's tickets, first-try passes, retries, verdicts, blocked tickets, approvals, unblocks, tokens, cost and time. Reference: lint and tests pass, coverage 99% (with pytest-cov added for the run), 0 of 163 files over 500 lines.
- Tests: `tests/test_layout.py` (the JUnit report by requirement, the process numbers from a fake run log, the summary's lines, the coverage total, and an end-to-end run on a tiny suite and app).
- Docs: `docs/benchmarks/README.md` (rules, the folder, scoring), `docs/README.md`; DECISIONS 478.
