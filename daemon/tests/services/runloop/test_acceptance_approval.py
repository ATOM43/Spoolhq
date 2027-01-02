"""Acceptance cases written at plan approval: in the background, committed to main, and a
user-edited file kept when the plan is approved again."""

import threading
from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app, plan
from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import dump_cases, parse_cases, written_by_spoolhq
from spoolhq.services.git import commit_file
from spoolhq.services.projects import load_project
from spoolhq.services.runloop import PlanJobs, acceptance
from spoolhq.services.runs import RunKind, RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket
from tests.conftest import run_git
from tests.services.runloop.conftest import Transcripts
from tests.services.runloop.test_acceptance_run import (  # test_command: autouse
    CASES,
    GOOD,
    author,
    generated,
    test_command,  # noqa: F401
)
from tests.services.runloop.test_effort import use_efforts

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]


def drafts(workspace: Path) -> None:
    """Every ticket back to ``draft``, as a fresh plan leaves them."""
    for path in (workspace / "tickets").glob("T0*.md"):
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("status: ready", "status: draft"), encoding="utf-8")


def test_approving_a_plan_commits_its_tickets_cases_in_the_background(
    transcripts: Transcripts,
    registry: RunRegistry,
    repo: Path,
    project: Path,
    projects_dir: Path,
    home: Path,
) -> None:
    generated(project)
    drafts(project)
    runner = FakeRunner([author(transcripts, GOOD, cache_reads=1000)])
    plans = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=runner)
    assert plans.approve("demo") == ("T01", "T02", "T03")
    plans.wait("demo", 30)

    committed = run_git(repo, "show", f"main:{CASES}")
    assert written_by_spoolhq(committed)
    assert (repo / CASES).read_text(encoding="utf-8") == committed  # the checkout follows
    assert len(runner.calls) == 1  # only T01 is a generated ticket
    run_log = registry.get("demo").run_log
    [run] = [r for r in run_log.list_runs() if r.kind is RunKind.PLAN]
    assert (run.status, run.reason) == (
        RunStatus.DONE,
        "acceptance cases written for 1 of 1 tickets",
    )
    usage = run_log.run_usage(run.id)
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens) == (1300, 75, 1000)
    assert usage.weighted_tokens == 300 + 75 + 100  # cache reads count a tenth (T175)
    assert load_ticket("demo", "T01", projects_dir=projects_dir).meta.status == "ready"


def test_the_cases_get_the_planners_effort(
    monkeypatch: pytest.MonkeyPatch,
    transcripts: Transcripts,
    registry: RunRegistry,
    project: Path,
    projects_dir: Path,
    home: Path,
) -> None:
    generated(project)
    drafts(project)
    planner = FakeRunner([author(transcripts, GOOD)])
    use_efforts(monkeypatch, projects_dir, planner)
    plans = PlanJobs(registry, projects_dir=projects_dir, home=home)
    plans.approve("demo")
    plans.wait("demo", 30)
    [run] = registry.get("demo").run_log.list_runs()
    assert run.reason == "acceptance cases written for 1 of 1 tickets"
    assert len(planner.calls) == 1


def test_spool_plan_approve_writes_the_same_cases_in_the_foreground(
    transcripts: Transcripts,
    repo: Path,
    project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generated(project)
    drafts(project)
    runner = FakeRunner([author(transcripts, GOOD)])
    monkeypatch.setattr(plan, "make_runner", lambda _project: runner)

    result = CliRunner().invoke(app, ["plan", "approve", "demo"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == "approved 3 tickets: T01, T02, T03"
    assert lines[1].startswith("T01 · acceptance · 2 cases committed to main (")
    assert lines[2] == "acceptance cases written for 1 of 1 tickets"
    assert written_by_spoolhq(run_git(repo, "show", f"main:{CASES}"))
    assert len(runner.calls) == 1


def test_a_failed_pass_at_approval_is_recorded_and_left_for_the_run(
    registry: RunRegistry, project: Path, projects_dir: Path, home: Path, repo: Path
) -> None:
    generated(project)
    drafts(project)
    plans = PlanJobs(registry, projects_dir=projects_dir, home=home, runner=FakeRunner([]))
    plans.approve("demo")
    plans.wait("demo", 30)
    [run] = registry.get("demo").run_log.list_runs()
    assert run.status is RunStatus.BLOCKED
    assert run.reason == (
        "acceptance cases written for 0 of 1 tickets; 1 failed and get another try when they run"
    )
    assert run_git(repo, "ls-tree", "--name-only", "main", CASES) == ""
    assert load_ticket("demo", "T01", projects_dir=projects_dir).meta.status == "ready"


def test_re_authoring_replaces_spoolhqs_file_but_keeps_one_the_user_edited(
    transcripts: Transcripts, repo: Path, project: Path, projects_dir: Path, home: Path
) -> None:
    generated(project)
    settings = load_project("demo", projects_dir=projects_dir)
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    lines: list[str] = []

    def again(answer: str) -> FakeRunner:
        runner = FakeRunner([author(transcripts, answer)])
        acceptance.author_plan(
            settings, project, [ticket], runner, home, cancel=threading.Event(), report=lines.append
        )
        return runner

    again(GOOD)
    first = run_git(repo, "show", f"main:{CASES}")
    again(GOOD.replace("hello exists", "hello is there"))  # unedited: replaced
    assert "hello is there" in run_git(repo, "show", f"main:{CASES}") != first

    edited = run_git(repo, "show", f"main:{CASES}").replace("hello is there", "mine")
    (repo / CASES).write_bytes(edited.encode())
    run_git(repo, "commit", "--quiet", "--no-verify", "-am", "edit the cases")
    runner = again(GOOD)
    assert runner.calls == []
    assert run_git(repo, "show", f"main:{CASES}") == edited
    assert lines[-1] == f"T01 · acceptance · kept {CASES}: edited since SpoolHQ wrote it"


def test_a_run_waits_for_the_approval_pass_and_uses_its_file(
    repo: Path, project: Path, projects_dir: Path, home: Path
) -> None:
    generated(project)
    settings = load_project("demo", projects_dir=projects_dir)
    ticket = load_ticket("demo", "T01", projects_dir=projects_dir)
    lock = acceptance._ticket_lock(settings, "T01")
    with lock:  # the approval pass holds it while it writes
        done: list[acceptance.Ensured] = []
        waiting = threading.Thread(
            target=lambda: done.append(
                acceptance.ensure_cases(settings, project, ticket, FakeRunner([]), home)
            )
        )
        waiting.start()
        waiting.join(0.2)
        assert done == []
        text = dump_cases("T01", parse_cases(f"ticket: T01\n{GOOD}", "T01"))
        commit_file(repo, "main", CASES, text.encode(), "spool: T01 acceptance cases")
    waiting.join(10)
    assert done == [acceptance.Ensured()]  # found the file: no second pass
