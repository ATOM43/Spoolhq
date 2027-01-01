"""When a template is chosen, and the settings a choice leads to."""

import json
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.projects import init_project, load_project, save_project
from spoolhq.services.stack import (
    STACK_FILE,
    Choice,
    can_choose,
    no_commands_reason,
    planned_stack,
    read_choice,
)
from spoolhq.services.templates import sources
from tests.conftest import run_git

pytestmark = pytest.mark.usefixtures("git_identity")
CHOICE = Choice(template="fixture", version="1", reason="It fits", inputs="x")


def track(repo: Path, *names: str) -> None:
    for name in names:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("x\n", encoding="utf-8")
    run_git(repo, "add", "--all")


def test_an_empty_project_can_choose(
    empty_project: Path, git_repo: Path, projects_dir: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    assert can_choose(settings)
    track(git_repo, "README.md", "LICENSE", ".gitignore", "docs/ui/references/a.png")
    assert can_choose(settings)
    assert no_commands_reason(settings) == "Generate a plan first; it chooses the stack"


@pytest.mark.parametrize("name", ["app.py", "README/app.py", "src/README.md", "pyproject.toml"])
def test_a_source_file_makes_it_existing_code(
    empty_project: Path, git_repo: Path, projects_dir: Path, name: str
) -> None:
    track(git_repo, name)
    settings = load_project("demo", projects_dir=projects_dir)
    assert not can_choose(settings)
    # It isn't committed, so the tickets wouldn't start from it.
    assert no_commands_reason(settings).startswith("SpoolHQ can't set up tests for this project")


def test_a_command_a_template_another_branch_or_no_commit(
    empty_project: Path, git_repo: Path, projects_dir: Path, tmp_path: Path
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    lint = settings.model_copy(deep=True)
    lint.commands.lint = "just lint"
    assert not can_choose(lint)
    assert not can_choose(planned_stack(settings, CHOICE).settings)
    run_git(git_repo, "switch", "--quiet", "--create", "other")
    assert not can_choose(settings)
    run_git(git_repo, "switch", "--quiet", "--orphan", "main2")
    assert not can_choose(settings.model_copy(update={"default_branch": "main2"}))
    assert not can_choose(settings.model_copy(update={"repo": str(tmp_path / "gone")}))


def test_a_folder_inside_a_repository_is_not_empty(
    git_repo: Path, projects_dir: Path, builtin_fixture: str
) -> None:
    track(git_repo, "sub/README.md", "app.py")
    init_project("sub", git_repo / "sub", projects_dir=projects_dir, commands={})
    assert not can_choose(load_project("sub", projects_dir=projects_dir))


def test_the_page_report_is_set_beside_the_users_own_smoke_settings(
    empty_project: Path, projects_dir: Path, builtin_fixture: str
) -> None:
    contract = sources.builtin_root() / builtin_fixture / "spoolhq-template.yaml"
    contract.write_text(contract.read_text("utf-8") + "ui_report: true\n", encoding="utf-8")
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.smoke.timeout_s = 77
    save_project(settings, projects_dir=projects_dir)
    smoke = planned_stack(load_project("demo", projects_dir=projects_dir), CHOICE).settings
    assert (smoke.gates.smoke.ui_report, smoke.gates.smoke.timeout_s) == (True, 77)


def test_the_users_settings_stay(empty_project: Path, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.gates.coverage_floor = 50
    save_project(settings, projects_dir=projects_dir)
    planned = planned_stack(load_project("demo", projects_dir=projects_dir), CHOICE).settings
    assert (planned.gates.coverage_floor, planned.gates.coverage_report) == (50, "cov.xml")
    assert planned.context.ui_spec is False
    assert planned.template is not None and planned.template.source == "fixture"


@pytest.mark.parametrize(
    "change", [{"template": "../x"}, {"template": "gone"}, {"extra": 1}, {"reason": "a\nb"}]
)
def test_a_stored_choice_is_checked_again(empty_project: Path, change: dict[str, Any]) -> None:
    path = empty_project / STACK_FILE
    path.parent.mkdir(exist_ok=True)
    path.write_text(CHOICE.model_dump_json(), encoding="utf-8")
    assert read_choice(empty_project) == CHOICE
    path.write_text(json.dumps({**CHOICE.model_dump(), **change}), encoding="utf-8")
    assert read_choice(empty_project) is None
