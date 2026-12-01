### T48 · Quality gates for projects

Stop weakened tests, leaked secrets and unreviewed dependencies from reaching main. *Depends on: T46 · 2 h*

- A built-in **test guard** gate: fails when the ticket's diff deletes test files or test functions, adds skip markers (`pytest.mark.skip`, `xfail`, `.skip(`, `.only(`), or lowers coverage below the base branch's, unless the ticket's "Done when" explicitly names the removal.
- A built-in **secret scan** of the diff: common key and token patterns and high-entropy strings in added lines; a hit fails the gate and never prints the secret itself.
- **New dependencies** in a lockfile or manifest send the ticket to approval through the merge policy, with the rule "Adds dependencies: <names>".
- The fastapi-react template's `just lint` gains what SpoolHQ uses on itself, where missing: mypy strict, ruff `S`, the UTF-8 rule, layer rules, and a coverage floor.

Done when:

- [ ] A ticket that deletes or skips a test fails the test guard
- [ ] A ticket that adds an API key fails the secret scan without printing it
- [ ] A ticket that adds a dependency waits for approval

## Progress

## T48 · Quality gates for projects

- CI first: main's latest Daemon tests run failed on Windows (`test_plain_role_names_load_and_save_byte_identically`): the test helper wrote `project.yaml` in text mode (CRLF) while SpoolHQ writes LF; fixed in its own commit (`newline="\n"` in `write_project`).
- Built-in gates (`services/runloop/quality.py`, after the command gates in `machine.run_gates`; `guards.ticket_changes` reads added, changed, renamed and deleted files with their old content and added lines from the merge base): **Test guard** (`services/gates/testguard.py`): a deleted test file, a removed `def test…` or named `it(`/`test(`, an added skip/focus marker (`pytest.mark.skip`, `pytest.skip(`, `unittest.skip`, `xfail`, `xdescribe(`, `xit(`, `.skip(`, `.only(`) in a file matching `gates.test_paths`, unless a "Done when" item names the file or test; **coverage**: with `gates.coverage_report` (Cobertura XML or a JSON summary) the total goes into `gates.json`, main's is stored in `<workspace>/coverage.json` at each merge (integration finish and merged PRs), and more than 0.5 points below fails ("Coverage fell from 91.2% to 88.4%"); no report or no stored total records and says so. **Secret scan** (`services/gates/secrets.py`): private keys, AWS ids, GitHub, Anthropic, OpenAI-style and Slack tokens, secret-named assignments, high-entropy quoted strings outside lockfiles, on added lines; `gates.secret_scan_allow` and `spoolhq:allow-secret`; "Possible secret in <path>:<line> (<pattern>)", never the value. Retry prompt: "The built-in gate (<command>) failed:".
- Merge policy: rule `new_dependencies` ("Adds dependencies: <names>" chip) from `pyproject.toml`, `package.json`, `Cargo.toml` and `requirements*.txt` names added between main and the squash (`services/runloop/dependencies.py`, stdlib parsers); `merge_policy.new_dependencies: approve | allow`.
- Template (`fastapi-react`) lint inventory: had mypy strict, ruff `S`, import-linter layers, ESLint boundaries, an 80% backend coverage floor; added `PLW1514` (preview limited to named rules). `just test` also writes `backend/coverage.xml` (git-ignored); the contract's new `coverage_report` sets `gates.coverage_report` in the generated `project.yaml`.
- Model names may contain `@` (`claude-x@20240620`); a leading `-` is still refused.
- Desktop: `gateLabel` names "Test guard" and "Secret scan"; `ruleLabel` shows the dependency chip.
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=happy` on its own port, a fresh `fastapi-react` project): T01 merged with install, lint, test, file_size, test_guard ("Coverage 100.0% recorded; main has none stored yet") and secret_scan all passed, and `coverage.json` held 100.0; a hand-made commit adding an `sk-ant-…` key on a test branch, scanned through `ticket_changes` + `scan_secrets`, printed "Possible secret in backend/app/core/keys.py:3 (Anthropic key)" and the key was in neither the output nor the daemon log.
- Tests: test guard (each failure kind and message, allowed by "Done when", rename, non-test files, coverage 88.4/90.9/90.7 and the notes), coverage reading and store, secret scan (each pattern, removed lines, assignments and their path/template exceptions, entropy and lockfiles, allow comment and path, a 250,000-character line), `ticket_changes`, dependency parsing per manifest kind with versions and lockfiles, the rule with and without a remote (approval cases), whole runs where a key goes back without appearing in gates.json, events, logs, reason or prompt and where the first merge stores coverage and a drop goes back, the template contract key, the generated project's lint, PLW1514 and coverage report, model names; Vitest for the Gates panel rows and the chip.
- Docs: `gates.md` (Test guard, Coverage, Secret scan), `merge-policy.md` (New dependencies), `integration.md`, `project-yaml.md`, `templates.md`, `agents.md`, `architecture.md`; DECISIONS 426–431.

## T48 follow-ups

- CI first: main's latest runs (T24) were green on every workflow; nothing to fix.
- Coverage: once `<workspace>/coverage.json` has main's total, a configured `gates.coverage_report` that is missing or unreadable fails the test guard ("Coverage report <path> wasn't written; the test command must write it"); with no stored total it is still skipped with a note, and without `coverage_report` nothing changes (`Coverage.problem`, `runloop/quality.py`).
- Redaction on write (`redact`, `redact_data`, `redact_file` in `services/gates/secrets.py`): the named patterns become `[redacted: <name>]` in agent events (`transcript.event_payload`, before the 20,000-character cut, so stored and streamed alike), `transcript.jsonl` (`append_transcript`), `diff.patch` and the JSON artifacts (`write_artifact`) and gate logs (`runner._run_gate`, before the excerpt); a private key's body is redacted line by line so the diff still parses.
- After a scan hit: `high_entropy_values` feeds `redact_attempt` (`services/runs/redaction.py`), which replaces the value in that attempt's files and event rows, dropping and recreating the `events_no_update` trigger inside one transaction under the run lock, with `secure_delete` and a WAL checkpoint.
- Not changed: the worktree and ticket branch keep the original (Discard removes them); older runs aren't rewritten.
- Tests: the coverage cases (stored total with a missing, unparseable or empty report; no stored total; no `coverage_report`); each named pattern, assignments, a private-key diff, a key after a JSON `\n`, normal text (git sha, UUID, a long word, a `~/` token path) untouched, CRLF and non-UTF-8 bytes kept; agent message, tool call, tool result and file edit payloads; gate log and excerpt; artifacts on write and through the artifact API; `redact_attempt` on files and events of one attempt only, with events still append-only; a WebSocket client receiving redacted agent events; whole runs where an `sk-ant-` key appears nowhere in events, the bus, the run folders, `state.db` and its WAL, logs or the prompt, and where a high-entropy value is gone after the scan.
- Docs: `gates.md` (Coverage, Secret scan · Redaction), `runs.md` (Redaction); DECISIONS 443–445.
