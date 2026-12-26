"""The plan of a new stack: its setup ticket, and the approval that names it."""

import json
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PlannerError,
    PlanResult,
    approval,
    approve_plan,
    generate_plan,
    plan_overview,
)
from spoolhq.services.projects import ProjectError, load_project
from spoolhq.services.scheduler.create import used_ids
from spoolhq.services.stack import apply, ensure_stack, read_setup
from spoolhq.services.tickets import list_tickets
from tests.conftest import new_stack_plan, new_stack_transcript, plan_transcript, run_git
from tests.services.planner.test_store import write

pytestmark = pytest.mark.usefixtures("git_identity", "fake_programs")
Plan = Callable[..., tuple[PlanResult, FakeRunner]]


@pytest.fixture
def plan(empty_project: Path, projects_dir: Path, home: Path, tmp_path: Path) -> Plan:
    """Plans ``demo`` on a new stack, the planner answering with each of ``answers``."""

    def run(*answers: dict[str, Any], before: Callable[[], object] | None = None) -> Any:
        step = ensure_stack(
            load_project("demo", projects_dir=projects_dir),
            FakeRunner(new_stack_transcript(tmp_path / "stack.jsonl")),
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
        )
        assert step.stack is not None, step.error
        files = [plan_transcript(tmp_path / f"p{n}.jsonl", a) for n, a in enumerate(answers)]
        runner = FakeRunner(files)
        result = generate_plan(
            "demo",
            runner,
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
            stack=step.stack,
            on_event=lambda event: before() if before else None,
        )
        return result, runner

    return run


def tickets(projects_dir: Path) -> dict[str, Any]:
    return {t.id: t for t in list_tickets("demo", projects_dir=projects_dir).tickets}


def problems(projects_dir: Path) -> list[tuple[str, tuple[str, ...]]]:
    found = plan_overview("demo", projects_dir=projects_dir).problems
    return [(problem.code, problem.ticket_ids) for problem in found]


def test_the_setup_ticket_gets_its_fixed_scope(
    plan: Plan, empty_project: Path, projects_dir: Path
) -> None:
    result, runner = plan(new_stack_plan())
    assert result.error is None
    [(prompt, policy)] = runner.calls
    assert policy.worktree == load_project("demo", projects_dir=projects_dir).repo_path
    assert "<new_stack>" in prompt and "Python (pyproject.toml): typer, pytest" in prompt
    assert "- lock: just lock" in prompt and "sets the project up" in prompt
    found = tickets(projects_dir)
    for text in (
        "`install`, `lock`, `lint`, `format`, `format-check` and `test`",
        "`just lock` writes only lockfiles",
        "only the approved dependencies: Python (pyproject.toml): typer, pytest",
        "`.gitignore`",
        "no lockfile, no CI workflow and no agent settings",
    ):
        assert text in found["T01"].body and text not in found["T02"].body
    record = json.loads((empty_project / ".spoolhq/plan.json").read_text(encoding="utf-8"))
    assert record["setup"] == "T01" and "template" not in record
    assert plan_overview("demo", projects_dir=projects_dir).setup_ticket == "T01"
    assert problems(projects_dir) == []


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"b": {"depends_on": []}}, "T02: must depend on T01"),
        (
            {"a": {"depends_on": ["T02"]}, "b": {"depends_on": []}},
            "T01: sets the project up, so it can't depend on another ticket",
        ),
    ],
)
def test_a_plan_around_the_setup_ticket_is_asked_again_once(
    plan: Plan, projects_dir: Path, changes: dict[str, Any], error: str
) -> None:
    result, runner = plan(new_stack_plan(**changes), new_stack_plan())
    assert result.error is None and error in runner.calls[1][0]
    result, _ = plan(new_stack_plan(**changes), new_stack_plan(**changes))
    assert error in (result.error or "")


def test_a_renumbered_setup_ticket_keeps_its_role(
    plan: Plan, empty_project: Path, projects_dir: Path
) -> None:
    done = False

    def add() -> None:  # someone writes T01 while the planner works
        nonlocal done
        if not done:
            done = True
            write(empty_project / "tickets", "T01", status="done")

    result, _ = plan(new_stack_plan(), before=add)
    assert result.error is None
    assert result.renumbered == ("T01 is now T04: the number was taken while planning",)
    record = json.loads((empty_project / ".spoolhq/plan.json").read_text(encoding="utf-8"))
    assert record["setup"] == "T04"
    approve_plan("demo", projects_dir=projects_dir)
    setup = read_setup(empty_project)
    assert setup is not None and setup.ticket == "T04"


def test_an_edited_plan_is_refused_when_a_ticket_no_longer_waits_for_the_setup(
    plan: Plan, empty_project: Path, projects_dir: Path
) -> None:
    plan(new_stack_plan())
    second = next((empty_project / "tickets").glob("T02-*"))
    text = second.read_text(encoding="utf-8")
    second.write_text(text.replace("depends_on: [T01]", "depends_on: []"), encoding="utf-8")
    assert problems(projects_dir) == [("setup_ticket", ("T02",)), ("setup_ticket", ("T03",))]
    with pytest.raises(PlannerError, match="T02 doesn't depend on T01, which sets the project"):
        approve_plan("demo", projects_dir=projects_dir)

    second.write_text(text, encoding="utf-8")
    first = next((empty_project / "tickets").glob("T01-*"))
    first.write_text(first.read_text(encoding="utf-8") + "\nMy note\n", encoding="utf-8")
    assert problems(projects_dir) == []  # it may be edited
    for path in (first, second):
        path.unlink()
    third = next((empty_project / "tickets").glob("T03-*"))
    text = third.read_text(encoding="utf-8")
    third.write_text(text.replace("depends_on: [T02]", "depends_on: []"), encoding="utf-8")
    assert problems(projects_dir) == [("setup_ticket", ())]
    with pytest.raises(PlannerError, match="T01, the ticket that sets the project up, is gone"):
        approve_plan("demo", projects_dir=projects_dir)
    assert read_setup(empty_project) is None


def test_an_edited_setup_ticket_stays_the_only_one_in_a_new_plan(
    plan: Plan, empty_project: Path, projects_dir: Path
) -> None:
    plan(new_stack_plan())
    first = next((empty_project / "tickets").glob("T01-*"))
    first.write_text(first.read_text(encoding="utf-8") + "\nMy note\n", encoding="utf-8")
    again = {"tickets": new_stack_plan()["tickets"][1:]}
    result, runner = plan(again)
    assert result.error is None
    assert "T01 in `<kept_tickets>` already sets the project up" in runner.calls[0][0]
    assert plan_overview("demo", projects_dir=projects_dir).setup_ticket == "T01"
    assert "Add a `justfile`" not in tickets(projects_dir)["T02"].body
    assert problems(projects_dir) == []


def test_approval_sets_the_commands_and_names_the_ticket_only(
    plan: Plan, empty_project: Path, git_repo: Path, projects_dir: Path
) -> None:
    plan(new_stack_plan())
    head = run_git(git_repo, "rev-parse", "main")
    assert approve_plan("demo", projects_dir=projects_dir) == ("T01", "T02", "T03")
    commands = load_project("demo", projects_dir=projects_dir).commands
    assert commands.lock == "just lock" and commands.smoke is None and commands.start is None
    assert json.loads((empty_project / ".spoolhq/setup.json").read_text(encoding="utf-8")) == {
        "ticket": "T01",
        "languages": ["python"],
        "dependencies": {"python": ["typer", "pytest"]},
    }
    assert run_git(git_repo, "rev-parse", "main") == head
    assert run_git(git_repo, "status", "--porcelain", "--untracked-files=all") == ""
    assert not (empty_project / "TEMPLATE.md").exists()
    # No later ticket may take the id, and with it the rules.
    assert "T01" in used_ids("demo", empty_project, projects_dir=projects_dir)


@pytest.mark.parametrize("step", ["save_project", "write_atomic", "tickets"])
def test_a_failure_in_approval_leaves_everything(
    plan: Plan,
    empty_project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    plan(new_stack_plan())

    def state() -> Sequence[tuple[str, bytes]]:
        files = (path for path in sorted(empty_project.rglob("*")) if path.is_file())
        return [(str(p), p.read_bytes()) for p in files if p.suffix != ".lock"]

    def fail(*_args: object, **_kwargs: object) -> None:
        raise ProjectError("disk full") if step == "save_project" else OSError("disk full")

    before = state()
    owner, name = (approval, "replace_all") if step == "tickets" else (apply, step)
    monkeypatch.setattr(owner, name, fail)
    with pytest.raises(PlannerError, match="cannot apply the new stack; nothing changed: disk"):
        approve_plan("demo", projects_dir=projects_dir)
    assert state() == before and read_setup(empty_project) is None


def test_another_stack_since_the_plan_is_refused(
    plan: Plan, empty_project: Path, projects_dir: Path
) -> None:
    plan(new_stack_plan())
    file = empty_project / ".spoolhq/stack.json"
    data = json.loads(file.read_text(encoding="utf-8"))
    data["stack"]["dependencies"]["python"].append("requests")
    file.write_text(json.dumps(data), encoding="utf-8")
    assert problems(projects_dir) == [("stack_changed", ())]
