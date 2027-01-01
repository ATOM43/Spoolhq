"""A stack no template covers: the answer's second form, the programs and the settings."""

import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects import load_project
from spoolhq.services.stack import (
    STACK_FILE,
    NewStack,
    Setup,
    StackStep,
    ensure_stack,
    new_stack,
    read_choice,
    read_setup,
)
from spoolhq.services.stack.new_stack import missing_programs, setup_scope, stack_programs
from tests.conftest import NEW_STACK, new_stack_transcript, plan_transcript

EVERY = {"python": ["typer"], "node": ["@types/node", "vite"], "rust": ["serde_json"]}


def choose(runner: FakeRunner, projects_dir: Path, home: Path) -> StackStep:
    return ensure_stack(
        load_project("demo", projects_dir=projects_dir),
        runner,
        projects_dir=projects_dir,
        home=home,
        cancel=threading.Event(),
    )


def python(*names: str, **changes: Any) -> dict[str, Any]:
    return {**NEW_STACK, "dependencies": {"python": list(names)}, **changes}


@pytest.mark.usefixtures("fake_programs")
def test_a_new_stack_is_stored_reused_and_brings_fixed_commands(
    empty_project: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    runner = FakeRunner(new_stack_transcript(tmp_path / "n.jsonl"))
    before = (empty_project / "project.yaml").read_bytes()
    step = choose(runner, projects_dir, home)
    assert step.error is None and step.stack is not None
    assert step.stack.settings.commands.model_dump(exclude_none=True) == {
        "install": "just install",
        "lint": "just lint",
        "test": "just test",
        "format": "just format",
        "format_check": "just format-check",
        "lock": "just lock",
    }
    assert step.stack.settings.template is None and step.stack.description is None
    assert "typer, pytest" in step.stack.design_description
    assert (empty_project / "project.yaml").read_bytes() == before
    assert read_choice(empty_project) == step.stack.choice
    assert choose(runner, projects_dir, home).reused == "unchanged, reused"


@pytest.mark.usefixtures("fake_programs")
@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"stack": python("a", languages=["go"])}, "<stack> stack.languages"),
        ({"stack": python("a", languages=["python", "python"])}, "names one twice"),
        ({"stack": python("a", languages=[])}, "<stack> stack.languages"),
        ({"stack": python("a", languages=["python", "node"])}, "exactly the languages as keys"),
        ({"stack": {**NEW_STACK, "dependencies": {"node": ["a"]}}}, "exactly the languages"),
        ({"stack": python("../x")}, "is not a python package name"),
        ({"stack": python("a b")}, "is not a python package name"),
        ({"stack": python("git+https://example.com/x")}, "is not a python package name"),
        ({"stack": python("typer==1.0")}, "is not a python package name"),
        ({"stack": python("typer\n")}, "is not a python package name"),
        ({"stack": python("Type.R", "type-r")}, "names a dependency twice"),
        ({"stack": python(*(f"p{n}" for n in range(41)))}, "has 41 dependencies, at most 40"),
        ({"stack": python("a", install="rm -rf /")}, "<stack> stack.install"),
        ({"stack": python("a", summary="a\nb")}, "one non-empty line"),
        ({"stack": python("a", summary="x" * 301)}, "at most 300"),
        ({"template": "fixture", "stack": NEW_STACK}, "a template or a stack, not both"),
    ],
)
def test_an_invalid_stack_is_asked_again_once(
    empty_project: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
    answer: dict[str, Any],
    error: str,
) -> None:
    text = json.dumps({"template": None, "reason": "x", **answer})
    bad = plan_transcript(tmp_path / "bad.jsonl", f"<stack>{text}</stack>")
    runner = FakeRunner([bad, new_stack_transcript(tmp_path / "good.jsonl")])
    assert choose(runner, projects_dir, home).stack is not None
    assert error in runner.calls[1][0]
    (empty_project / STACK_FILE).unlink()

    step = choose(FakeRunner([bad, bad]), projects_dir, home)
    assert step.stack is None and error in (step.error or "")
    assert not (empty_project / STACK_FILE).exists()


def test_every_language_and_its_names() -> None:
    stack = NewStack.model_validate_json(
        json.dumps({"summary": "All", "languages": list(EVERY), "dependencies": EVERY})
    )
    assert stack.approves("python", "Typer") and stack.approves("node", "@types/node")
    assert not stack.approves("node", "typer") and not stack.approves("rust", "serde-json")
    forty = {**NEW_STACK, "dependencies": {"python": [f"p{n}" for n in range(40)]}}
    assert NewStack.model_validate_json(json.dumps(forty))


def test_the_programs_are_looked_up_on_the_gates_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_programs: Path
) -> None:
    monkeypatch.setenv("PATH", os.fspath(fake_programs))
    stack = NewStack.model_validate_json(
        json.dumps({"summary": "All", "languages": list(EVERY), "dependencies": EVERY})
    )
    assert missing_programs(stack_programs(stack), tmp_path) == ["node", "pnpm", "cargo"]


def test_a_missing_program_ends_planning_and_writes_nothing(
    empty_project: Path,
    projects_dir: Path,
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def find(program: str, env: object, cwd: object) -> str | None:
        return None if program == "uv" else program

    runner = FakeRunner(new_stack_transcript(tmp_path / "n.jsonl"))
    monkeypatch.setattr(new_stack, "resolve_program", find)
    files = sorted(empty_project.rglob("*"))
    step = choose(runner, projects_dir, home)
    assert step.error == "This stack needs uv, which isn't installed"
    assert sorted(empty_project.rglob("*")) == files

    monkeypatch.setattr(new_stack, "resolve_program", lambda program, env, cwd: program)
    assert choose(runner, projects_dir, home).stack is not None
    monkeypatch.setattr(new_stack, "resolve_program", find)  # a stored choice needs it too
    assert choose(runner, projects_dir, home).error == step.error


@pytest.mark.usefixtures("fake_programs")
def test_a_prompt_in_the_workspace_is_ignored(
    empty_project: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    (empty_project / "prompts").mkdir(exist_ok=True)
    (empty_project / "prompts" / "stack.md.j2").write_text("MINE {{ broken", encoding="utf-8")
    runner = FakeRunner(new_stack_transcript(tmp_path / "n.jsonl"))
    assert choose(runner, projects_dir, home).stack is not None
    assert "MINE" not in runner.calls[0][0] and "exactly one" in runner.calls[0][0]


def test_a_t123_choice_is_still_read_and_a_damaged_one_is_not(empty_project: Path) -> None:
    file = empty_project / STACK_FILE
    file.parent.mkdir(exist_ok=True)
    old = {"template": "fixture", "version": "1", "reason": "It fits", "inputs": "x"}
    file.write_text(json.dumps(old), encoding="utf-8")
    choice = read_choice(empty_project)
    assert choice is not None and (choice.template, choice.stack) == ("fixture", None)
    for wrong in ({"template": None}, {"stack": NEW_STACK}):
        file.write_text(json.dumps({**old, **wrong}), encoding="utf-8")
        assert read_choice(empty_project) is None


def test_setup_json_that_spoolhq_would_not_write_counts_for_nothing(empty_project: Path) -> None:
    file = empty_project / ".spoolhq" / "setup.json"
    file.parent.mkdir(exist_ok=True)
    assert read_setup(empty_project) is None
    good = {"ticket": "T01", "languages": ["python"], "dependencies": {"python": ["typer"]}}
    file.write_text(json.dumps(good), encoding="utf-8")
    assert read_setup(empty_project) == Setup.model_validate_json(json.dumps(good))
    file.write_text(json.dumps({**good, "dependencies": {"python": ["../x"]}}), encoding="utf-8")
    assert read_setup(empty_project) is None


def test_the_setup_ticket_downloads_what_its_tests_need() -> None:
    scope = setup_scope(NewStack.model_validate_json(json.dumps(NEW_STACK)))
    assert (
        "`just install` also downloads everything that `just lint` and `just test` need, a"
        " browser for browser tests included"
    ) in scope
    assert "Browser tests run in `just test` only if they start and stop their own server" in scope
