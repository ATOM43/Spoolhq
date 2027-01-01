"""The plan of existing code without a test command: its setup ticket, and the approval."""

import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.planner import (
    PlannerError,
    add_feature,
    approval,
    approve_plan,
    generate_plan,
    plan_overview,
)
from spoolhq.services.projects import Commands, ProjectError, load_project, save_project
from spoolhq.services.stack import apply, ensure_stack, new_stack, read_setup
from spoolhq.services.stack.setup import SETUP_FILE, Setup
from spoolhq.services.tickets import Report, list_tickets
from tests.conftest import (
    CODE,
    make_github_remote,
    new_stack_plan,
    plan_transcript,
    run_git,
    setup_transcript,
    write_code,
)

pytestmark = pytest.mark.usefixtures("git_identity")
TASK = "`loans overdue` prints every loan that is late, with the reader and the days."
Plan = Callable[..., FakeRunner]


@pytest.fixture
def plan(code_project: Path, projects_dir: Path, home: Path, tmp_path: Path) -> Plan:
    def run(*answers: dict[str, Any], feature: str | None = None) -> FakeRunner:
        step = ensure_stack(
            load_project("demo", projects_dir=projects_dir),
            FakeRunner(setup_transcript(tmp_path / "setup.jsonl")),
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
        )
        assert step.stack is not None, step.error
        spec = TASK if feature else None
        files = [
            plan_transcript(tmp_path / f"p{n}.jsonl", a, spec=spec) for n, a in enumerate(answers)
        ]
        runner = FakeRunner(files)
        result = generate_plan(
            "demo",
            runner,
            projects_dir=projects_dir,
            home=home,
            cancel=threading.Event(),
            stack=step.stack,
            feature=feature,
        )
        assert result.error is None, result.error
        return runner

    return run


def bodies(projects_dir: Path) -> dict[str, str]:
    return {t.id: t.body for t in list_tickets("demo", projects_dir=projects_dir).tickets}


def problems(projects_dir: Path) -> list[str]:
    return [p.code for p in plan_overview("demo", projects_dir=projects_dir).problems]


@pytest.mark.parametrize("subject", ["product", "feature", "fix"])
def test_the_first_ticket_sets_the_commands_up(
    plan: Plan, code_project: Path, projects_dir: Path, subject: str
) -> None:
    work = None
    if subject == "feature":
        work = add_feature("demo", "Late loans", TASK, projects_dir=projects_dir).id
    elif subject == "fix":
        report = Report("It prints nothing.", TASK, "").text
        work = add_feature("demo", "No loans", report, kind="bug", projects_dir=projects_dir).id
    loose = new_stack_plan(b={"depends_on": []})
    runner = plan(loose, new_stack_plan(), feature=work)
    assert "T02: must depend on T01" in runner.calls[1][0]
    prompt = runner.calls[0][0]
    for text in (
        "The project has code, but no test command yet.",
        "a test that fails already is left out by its name",
        "holds only what is special about this project",
        f"Besides the tickets for the {subject} itself",
        "## What the first ticket sets up",
        "The code is there already: Python with uv",
        "Packages to add:\n- Python (pyproject.toml): pytest, ruff",
        "- test: just test (the first ticket adds it)",
    ):
        assert text in prompt
    assert "has no code yet" not in prompt and "isn't in the repository yet" not in prompt
    found = bodies(projects_dir)
    told = prompt.split("\n<added_scope>\n")[1].split("\n</added_scope>")[0].splitlines()
    assert "- Change no product code and no existing test" in told
    assert found["T01"].count("\n- ") > len(told) > 5
    assert all(found["T01"].count(line) == 1 for line in told)  # the same lines, each once
    assert "Change no product code" in found["T01"] and "Change no product" not in found["T02"]
    assert "Add a `justfile`" not in found["T01"]
    assert plan_overview("demo", projects_dir=projects_dir).setup_ticket == "T01"
    assert problems(projects_dir) == []


def test_an_edited_setup_ticket_stays_the_only_one(
    plan: Plan, code_project: Path, projects_dir: Path
) -> None:
    plan(new_stack_plan())
    first = next((code_project / "tickets").glob("T01-*"))
    first.write_text(first.read_text("utf-8") + "\nMy note\n", encoding="utf-8")
    runner = plan({"tickets": new_stack_plan()["tickets"][1:]})
    assert "T01 in `<kept_tickets>` already does that" in runner.calls[0][0]
    assert "added_scope" not in runner.calls[0][0]
    assert "Change no product code" not in bodies(projects_dir)["T02"]
    assert plan_overview("demo", projects_dir=projects_dir).setup_ticket == "T01"
    assert problems(projects_dir) == []


@pytest.mark.parametrize(
    ("files", "packages", "named"),
    [
        (
            {"package.json": '{"name": "loans"}', "pnpm-lock.yaml": ""},
            {"node": ["eslint"]},
            ("Node with pnpm", "Node (package.json): eslint"),
        ),
        (
            {"Cargo.toml": '[package]\nname = "loans"\nversion = "0.1.0"\n'},
            {"rust": []},
            ("Rust with cargo", "Rust (Cargo.toml)"),
        ),
    ],
)
def test_node_and_rust(
    code_project: Path,
    git_repo: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, str | None],
    packages: dict[str, list[str]],
    named: tuple[str, str],
) -> None:
    write_code(git_repo, {**dict.fromkeys(CODE), **files})
    monkeypatch.setattr(new_stack, "resolve_program", lambda program, *_args: program)
    step = ensure_stack(
        load_project("demo", projects_dir=projects_dir),
        FakeRunner(setup_transcript(tmp_path / "setup.jsonl", packages)),
        projects_dir=projects_dir,
        home=home,
        cancel=threading.Event(),
    )
    runner = FakeRunner(plan_transcript(tmp_path / "plan.jsonl", new_stack_plan()))
    result = generate_plan(
        "demo",
        runner,
        projects_dir=projects_dir,
        home=home,
        cancel=threading.Event(),
        stack=step.stack,
    )
    assert result.error is None, result.error
    assert all(text in runner.calls[0][0] for text in named)
    assert named[0] in bodies(projects_dir)["T01"]
    approve_plan("demo", projects_dir=projects_dir)
    setup = read_setup(code_project)
    assert setup is not None and setup.existing and list(setup.dependencies) == list(packages)
    assert load_project("demo", projects_dir=projects_dir).commands.test == "just test"


# --- approving ------------------------------------------------------------------------


@pytest.mark.parametrize("place", ["alone", "remote"])
def test_approval_sets_the_commands(
    plan: Plan,
    code_project: Path,
    git_repo: Path,
    projects_dir: Path,
    tmp_path: Path,
    place: str,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings = settings.model_copy(update={"commands": Commands(lint="make lint")})
    save_project(settings, projects_dir=projects_dir)
    plan(new_stack_plan())
    if place == "remote":
        make_github_remote(git_repo, tmp_path / "bare.git")
    head = run_git(git_repo, "rev-parse", "main")
    assert approve_plan("demo", projects_dir=projects_dir) == ("T01", "T02", "T03")
    commands = load_project("demo", projects_dir=projects_dir).commands
    assert commands.model_dump(exclude_none=True) == {
        "install": "just install",
        "lint": "make lint",
        "test": "just test",
        "lock": "just lock",
    }
    assert json.loads((code_project / SETUP_FILE).read_text("utf-8")) == {
        "ticket": "T01",
        "languages": ["python"],
        "dependencies": {"python": ["pytest", "ruff"]},
        "existing": True,
    }
    assert run_git(git_repo, "rev-parse", "main") == head
    assert run_git(git_repo, "status", "--porcelain") == ""


def test_an_older_setup_file_stays_valid() -> None:
    old = {"ticket": "T01", "languages": ["python"], "dependencies": {"python": ["typer"]}}
    setup = Setup.model_validate_json(json.dumps(old))
    assert not setup.existing and json.loads(setup.as_text()) == old


@pytest.mark.parametrize("step", ["save_project", "write_atomic", "tickets"])
def test_a_failure_in_approval_leaves_everything(
    plan: Plan,
    code_project: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    plan(new_stack_plan())

    def state() -> dict[str, bytes]:
        files = (path for path in code_project.rglob("*") if path.is_file())
        return {str(p): p.read_bytes() for p in files if p.suffix != ".lock"}

    def fail(*_args: object, **_kwargs: object) -> None:
        raise ProjectError("disk full") if step == "save_project" else OSError("disk full")

    before = state()
    owner, name = (approval, "replace_all") if step == "tickets" else (apply, step)
    monkeypatch.setattr(owner, name, fail)
    with pytest.raises(PlannerError, match="cannot apply the setup; nothing changed: disk"):
        approve_plan("demo", projects_dir=projects_dir)
    assert state() == before and read_setup(code_project) is None


@pytest.mark.parametrize(
    ("files", "lint", "changed"),
    [
        ({"loans/late.py": "x = 1\n"}, None, False),
        ({"pyproject.toml": CODE["pyproject.toml"].replace("rich", "click")}, None, False),
        ({"pyproject.toml": CODE["pyproject.toml"].replace("rich", "ruff")}, None, True),
        ({"web/package.json": "{}"}, None, True),
        ({"poetry.lock": ""}, None, True),
        ({}, "make lint", True),
    ],
)
def test_another_stack_since_the_plan_is_refused(
    plan: Plan,
    git_repo: Path,
    projects_dir: Path,
    files: dict[str, str | None],
    lint: str | None,
    changed: bool,
) -> None:
    plan(new_stack_plan())
    write_code(git_repo, files)
    if lint:
        settings = load_project("demo", projects_dir=projects_dir)
        settings = settings.model_copy(update={"commands": Commands(lint=lint)})
        save_project(settings, projects_dir=projects_dir)
    assert problems(projects_dir) == (["stack_changed"] if changed else [])
    if changed:
        with pytest.raises(PlannerError, match="re-plan|Re-plan|again"):
            approve_plan("demo", projects_dir=projects_dir)
