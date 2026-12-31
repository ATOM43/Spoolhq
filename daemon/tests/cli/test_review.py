"""`spool review`."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app, review
from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runs import EventKind, RunLog
from spoolhq.services.uispec import parse_ui_spec, split_spec
from tests.conftest import (
    REVIEW_FIXTURES,
    UI_SPEC,
    FakeGraphify,
    commit_file,
    run_git,
    set_identity,
)

runner = CliRunner()
EVIDENCE = [{"file": "slugs.py", "location": "1-2"}]


@pytest.fixture
def repo(workspace: Path, git_repo: Path, isolated_git: None) -> Path:
    """The demo project with ticket T07 and parse_slug committed on a branch."""
    tickets = workspace / "tickets"
    tickets.mkdir(exist_ok=True)
    shutil.copyfile(REVIEW_FIXTURES / "T07-parse-slug.md", tickets / "T07-parse-slug.md")
    set_identity(git_repo)
    run_git(git_repo, "checkout", "--quiet", "-b", "feat/T07-parse-slug")
    commit_file(git_repo, "slugs.py", "def parse_slug(text):\n    return text\n", "T07")
    return git_repo


def fake(monkeypatch: pytest.MonkeyPatch, *names: str) -> FakeRunner:
    runner_ = FakeRunner([REVIEW_FIXTURES / f"{name}.jsonl" for name in names])
    monkeypatch.setattr(review, "make_runner", lambda project: runner_)
    return runner_


def test_changes_requested_exits_1(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = fake(monkeypatch, "changes_requested")

    result = runner.invoke(app, ["review", "demo", "T07", "--path", str(repo)])

    assert result.exit_code == 1, result.stderr
    assert result.stdout.splitlines() == [
        "✓ 1. `parse_slug` exists in `slugs.py` [slugs.py:parse_slug]",
        "✗ 2. A test covers parse_slug — no test for parse_slug [slugs.py:parse_slug]",
        "✓ 3. `just test` passes [slugs.py:parse_slug]",
        "verdict: changes_requested (item 2 is not met)",
    ]
    assert "not yet checked by the gates: 3. `just test` passes" in result.stderr
    [(prompt, policy)] = agent.calls
    assert "+def parse_slug(text):" in prompt
    assert policy.read_only
    assert policy.worktree == repo.resolve()


def test_the_code_map_says_what_it_does_and_why_there_is_none(
    repo: Path, monkeypatch: pytest.MonkeyPatch, fake_graphify: FakeGraphify
) -> None:
    agent = fake(monkeypatch, "approve", "approve")
    said = runner.invoke(app, ["review", "demo", "T07", "--path", str(repo)]).stderr
    assert said.count("mapping the code") == 1
    assert "no code map" not in said
    fake_graphify.configure(fail=["update", "full"])
    said = runner.invoke(app, ["review", "demo", "T07", "--path", str(repo)]).stderr
    assert said.count("no code map: graphify extract exited with code 1") == 1
    assert ["<code_map>" in prompt for prompt, _ in agent.calls] == [True, False]


def test_the_reviewer_gets_the_spec(
    repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = fake(monkeypatch, "approve", "approve")
    runner.invoke(app, ["review", "demo", "T07"])
    (workspace / "CONTEXT.md").write_text("Slugs are lower case.\n", encoding="utf-8")
    runner.invoke(app, ["review", "demo", "T07"])
    starter, written = (prompt for prompt, _ in agent.calls)
    assert "spec>" not in starter
    assert "<spec>" in written and "Slugs are lower case." in written


def test_the_reviewer_gets_the_tickets_part_of_the_ui_spec(
    repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = parse_ui_spec(UI_SPEC).spec
    assert spec is not None
    run_git(repo, "checkout", "--quiet", "main")
    (repo / "docs/ui/screens").mkdir(parents=True)
    for path, text in split_spec(spec, {}).items():
        commit_file(repo, path, text, path)
    run_git(repo, "checkout", "--quiet", "feat/T07-parse-slug")
    ticket = workspace / "tickets" / "T07-parse-slug.md"
    text = ticket.read_text("utf-8")
    ticket.write_text(text.replace("\n---\n", "\nscreens: [home, nope]\n---\n", 1), "utf-8")
    agent = fake(monkeypatch, "approve")
    result = runner.invoke(app, ["review", "demo", "T07"])
    assert "the UI spec on main has no screen 'nope'\n" in result.stderr
    assert "\n<ui_spec>\n" in agent.calls[0][0] and "A table of parts." in agent.calls[0][0]


def test_approve_exits_0_and_defaults_to_the_repo(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake(monkeypatch, "approve")
    result = runner.invoke(app, ["review", "demo", "T07", "--base", "main"])
    assert result.exit_code == 0, result.stderr
    assert result.stdout.splitlines()[-1].startswith("verdict: approved (every item is met")


def test_unfinished_run_exits_2(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, "usage_limited")
    result = runner.invoke(app, ["review", "demo", "T07", "--path", str(repo)])
    assert result.exit_code == 2
    assert "review did not finish: usage_limited" in result.stderr


def test_dirty_repo_is_refused(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = fake(monkeypatch, "approve")
    (repo / "notes.txt").write_text("not committed\n", encoding="utf-8")

    result = runner.invoke(app, ["review", "demo", "T07", "--path", str(repo)])

    assert result.exit_code == 1
    assert "has uncommitted changes; commit or stash them first" in result.stderr
    assert agent.calls == []


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["review", "demo", "T99"], "no ticket T99"),
        (["review", "nope", "T07"], "error:"),
        (["review", "demo", "T07", "--base", "no-such-branch"], "git diff"),
    ],
)
def test_errors(repo: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], message: str) -> None:
    fake(monkeypatch, "approve")
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert message in result.stderr


def test_not_a_repository(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake(monkeypatch, "approve")
    folder = tmp_path / "plain"
    folder.mkdir()
    result = runner.invoke(app, ["review", "demo", "T07", "--path", str(folder)])
    assert result.exit_code == 1
    assert "not a git repository" in result.stderr


def test_ticket_without_done_when_items(
    repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake(monkeypatch, "approve")
    ticket = workspace / "tickets" / "T07-parse-slug.md"
    text = ticket.read_text(encoding="utf-8")
    ticket.write_text(text.split("## Done when")[0], encoding="utf-8")
    result = runner.invoke(app, ["review", "demo", "T07", "--path", str(repo)])
    assert result.exit_code == 1
    assert "T07 has no 'Done when' items" in result.stderr


def test_not_checked_findings_and_ignored_parts_are_printed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Item 3 names a gate, so only item 2 is the plan's fault."""
    answer = {
        "items": [
            {"index": 1, "result": "met", "evidence": EVIDENCE, "reason": "r"},
            {"index": 2, "result": "met", "evidence": [], "reason": "the run note says so"},
            {"index": 3, "result": "not_checked", "evidence": [], "reason": "cannot run it"},
        ],
        "scope_findings": [
            {"file": "slugs.py", "reason": "not asked"},
            {"file": "gone.py", "reason": "not asked"},
        ],
        "verdict": "approve",
    }
    lines = (REVIEW_FIXTURES / "approve.jsonl").read_text(encoding="utf-8").splitlines()
    last = {**json.loads(lines[-1]), "result": f"<review>{json.dumps(answer)}</review>"}
    path = tmp_path / "answer.jsonl"
    path.write_text("\n".join([*lines[:-1], json.dumps(last)]) + "\n", encoding="utf-8")
    monkeypatch.setattr(review, "make_runner", lambda project: FakeRunner(path))

    result = runner.invoke(app, ["review", "demo", "T07"])

    assert result.exit_code == 1
    assert result.stdout.splitlines() == [
        "✓ 1. `parse_slug` exists in `slugs.py` [slugs.py:1-2]",
        "? not checked 2. A test covers parse_slug — the reviewer said met, but it named no file",
        "? not checked 3. `just test` passes — cannot run it",
        "✗ outside the scope: slugs.py — not asked",
        "verdict: changes_requested (items 2, 3 could not be checked; outside the ticket's "
        "scope: slugs.py)",
        'ignored: the reviewer stated a verdict ("approve"); code computes it',
        "ignored: scope finding dropped: gone.py is not in the change",
    ]
    assert 'could not verify "Done when" item 2 "A test covers' in result.stderr
    assert "item 3 " not in result.stderr


CASES = "tests/acceptance/T07.yaml"
RESOLVED = """\
ticket: T07
cases: []
resolved: [{item: 2, was: A test covers parse_slug, text: A test covers one slug}]
"""


def resolved_in_a_run(workspace: Path, sha: str) -> None:
    """A run of T07 whose resolver commit is ``sha``."""
    record = {"attempt": 1, "status": "applied", "fingerprint": "f", "block": "b"}
    record |= {"reason": "r", "changes": [], "commit": sha, "ignored": []}
    with RunLog(workspace, daemon_instance="test") as run_log:
        run_log.append_event(run_log.start_run("T07").id, EventKind.RESOLUTION, record)


@pytest.mark.parametrize("where", ["the run's commit", "main", "main, the commit gone"])
def test_the_resolved_wording_is_reviewed_until_the_user_edits_the_item(
    repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    ticket = workspace / "tickets" / "T07-parse-slug.md"
    text = ticket.read_text(encoding="utf-8").replace("status: ready", "status: blocked")
    ticket.write_text(text, encoding="utf-8")
    if where != "the run's commit":
        run_git(repo, "checkout", "--quiet", "main")
    (repo / CASES).parent.mkdir(parents=True)
    commit_file(repo, CASES, RESOLVED, "resolver")
    if where != "main":
        gone = where.endswith("gone")
        sha = "0" * 39 + "1" if gone else run_git(repo, "rev-parse", "HEAD").strip()
        resolved_in_a_run(workspace, sha)
    if where != "the run's commit":
        run_git(repo, "checkout", "--quiet", "feat/T07-parse-slug")

    agent = fake(monkeypatch, "approve")
    result = runner.invoke(app, ["review", "demo", "T07"])
    assert "2. A test covers one slug" in result.stdout, result.stderr
    assert "\n2. A test covers one slug\n" in agent.calls[0][0]
    assert "- [ ] A test covers one slug\n" in agent.calls[0][0]  # and the ticket's own text
    assert "] A test covers parse_slug" not in agent.calls[0][0]

    ticket.write_text(text.replace("covers parse_slug", "covers two slugs"), encoding="utf-8")
    agent = fake(monkeypatch, "approve")
    result = runner.invoke(app, ["review", "demo", "T07"])
    assert "2. A test covers two slugs" in result.stdout, result.stderr
    assert "] A test covers one slug" not in agent.calls[0][0]


def test_a_thrown_away_runs_resolution_does_not_count(
    repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ticket is ``ready`` again, so the run loop would judge its own words too."""
    (repo / CASES).parent.mkdir(parents=True)
    commit_file(repo, CASES, RESOLVED, "resolver")
    resolved_in_a_run(workspace, run_git(repo, "rev-parse", "HEAD").strip())
    fake(monkeypatch, "approve")
    result = runner.invoke(app, ["review", "demo", "T07"])
    assert "2. A test covers parse_slug" in result.stdout, result.stderr


def test_an_item_whose_cases_are_withdrawn_is_the_reviewers_as_in_a_run(
    repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ticket = workspace / "tickets" / "T07-parse-slug.md"
    text = ticket.read_text(encoding="utf-8")
    marked = "covers parse_slug <!-- check: gate:acceptance -->\n"
    ticket.write_text(text.replace("covers parse_slug\n", marked), encoding="utf-8")
    (repo / CASES).parent.mkdir(parents=True)
    case = "{name: c, item: 2, command: {argv: [%s], stdout: x}}"
    commit_file(repo, CASES, f"ticket: T07\ncases: [{case % 'python, -c, x'}]\n", "cases")

    fake(monkeypatch, "approve")
    result = runner.invoke(app, ["review", "demo", "T07"])
    assert "not yet checked by the gates: 3." in result.stderr
    assert "not yet checked by the gates: 2." not in result.stderr


def test_a_coverage_report_in_the_checkout_is_left_alone_and_not_offered(
    repo: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.coverage_report = "coverage.xml"
    save_project(settings, projects_dir=projects_dir)
    commit_file(repo, ".gitignore", "coverage.xml\n", "ignore")
    (repo / "coverage.xml").write_text('<coverage line-rate="0.99">', encoding="utf-8")
    agent = fake(monkeypatch, "approve")
    runner.invoke(app, ["review", "demo", "T07"])
    assert (repo / "coverage.xml").is_file()
    assert "written by the test gate" not in agent.calls[0][0]


def test_product_problems_are_checked_against_the_base_and_printed(
    repo: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    run_git(repo, "checkout", "--quiet", "main")
    commit_file(repo, "lib.py", "def slug(text): ...\n", "helper")
    (repo / "docs" / "decisions").mkdir(parents=True)
    commit_file(repo, "docs/decisions/api.md", "001. Keep slug\n", "decision")
    marked = "<!-- spoolhq:recent:start -->\n<!-- spoolhq:recent:end -->\n"
    commit_file(repo, "PROGRESS.md", marked, "progress")
    commit_file(repo, "DECISIONS.md", "001 · Keep slug · docs/decisions/api.md\n", "index")
    run_git(repo, "checkout", "--quiet", "feat/T07-parse-slug")
    run_git(repo, "merge", "--quiet", "--no-edit", "main")
    later = (workspace / "tickets" / "T07-parse-slug.md").read_text(encoding="utf-8")
    later = later.replace("id: T07", "id: T08")
    (workspace / "tickets" / "T08-later.md").write_text(later, encoding="utf-8")
    problem = {
        "kind": "duplicates",
        "file": "slugs.py",
        "location": "parse_slug",
        "against": {"file": "lib.py", "location": "slug"},
        "problem": "It is slug again.",
        "fix": "Import slug from lib.",
    }
    items = [{"index": i, "result": "met", "evidence": EVIDENCE, "reason": "r"} for i in (1, 2, 3)]
    replaced = {
        "kind": "contradicts",
        "against": {"file": "docs/decisions/api.md", "location": "001"},
        "replaces_decision": 1,
    }
    answer = {
        "items": items,
        "scope_findings": [],
        "product_problems": [
            problem,
            {**problem, **replaced},
            {**problem, "covered_by": "T08"},
            {**problem, "weight": "edge", "when": "Slugs an empty title."},
        ],
    }
    lines = (REVIEW_FIXTURES / "approve.jsonl").read_text(encoding="utf-8").splitlines()
    last = {**json.loads(lines[-1]), "result": f"<review>{json.dumps(answer)}</review>"}
    path = tmp_path / "answer.jsonl"
    path.write_text("\n".join([*lines[:-1], json.dumps(last)]) + "\n", encoding="utf-8")
    agent = FakeRunner([path])
    monkeypatch.setattr(review, "make_runner", lambda project: agent)

    result = runner.invoke(app, ["review", "demo", "T07"])

    said = "duplicates [slugs.py:parse_slug and lib.py:slug] — It is slug again. "
    assert f"✗ sent back: {said}Fix: Import slug from lib." in result.stdout
    assert f"→ left for T08: {said}" in result.stdout
    assert "→ replaces decision 001: contradicts [slugs.py:parse_slug and docs/d" in result.stdout
    assert f"→ follow-up: {said}When: Slugs an empty title. Fix: " in result.stdout
    assert "problems with the rest of the product: duplicates in slugs.py" in result.stdout
    assert result.exit_code == 1
    assert "\n<plan>\n" in agent.calls[0][0]
