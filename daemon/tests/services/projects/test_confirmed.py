"""What a confirmation covers, and what asks for a new one (T139)."""

import json
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.projects import (
    NotConfirmed,
    ProjectError,
    confirm,
    load_project,
    open_plan,
    save_project,
    settings_to_run,
    unconfirmed,
)
from spoolhq.services.projects.confirmed import CONFIRMED_FILE, Unconfirmed
from spoolhq.services.stack import confirmed_setup, read_setup
from tests.repo_plan import commit_plan, confirm_now, make_repo_project
from tests.services.projects.test_committed import SETUP

SHARED: dict[str, Any] = {
    "commands": {"install": "just install", "test": "just test"},
    "gates": {"acceptance": {"start": "just start"}, "secret_scan_allow": ["docs/**"]},
    "merge_policy": {"max_diff_lines": 300},
    "limits": {"gate_retries": 2},
}


def changed(path: str, value: object) -> str:
    data = json.loads(json.dumps(SHARED))
    *sections, key = path.split(".")
    place = data
    for section in sections:
        place = place.setdefault(section, {})
    if value is None:
        del place[key]
    else:
        place[key] = value
    return json.dumps(data)


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path) -> Path:
    files = {"project.yaml": json.dumps(SHARED), "setup.json": SETUP.model_dump_json()}
    path = make_repo_project(git_repo, projects_dir, files)
    confirm_now(projects_dir)
    return path


def found(projects_dir: Path) -> Unconfirmed | None:
    return unconfirmed("demo", open_plan("demo", projects_dir=projects_dir))


def asked(projects_dir: Path) -> dict[str, tuple[str | None, str | None]]:
    """What the user is asked about; nothing runs exactly while there is something."""
    result = found(projects_dir)
    if result is None:
        settings_to_run("demo", projects_dir=projects_dir)
        return {}
    with pytest.raises(NotConfirmed):
        settings_to_run("demo", projects_dir=projects_dir)
    load_project("demo", projects_dir=projects_dir)  # reading works all the same
    return {change.name: (change.before, change.after) for change in result.changes}


def test_the_first_time_every_value_is_shown(workspace: Path, projects_dir: Path) -> None:
    (workspace / CONFIRMED_FILE).unlink()
    shown = asked(projects_dir)
    assert shown["commands.install"] == (None, "just install")
    assert shown["gates.acceptance.start"] == (None, "just start")
    assert shown["limits.gate_retries"] == (None, "2")
    assert "setup.json: ticket" in shown and "commands.lint" not in shown
    assert not [name for name in shown if name.startswith(("context", "notes", "gates.sandbox"))]
    result = found(projects_dir)
    assert result is not None and result.first
    confirm_now(projects_dir)
    assert asked(projects_dir) == {}


@pytest.mark.parametrize(
    ("path", "value", "before", "after"),
    [
        ("commands.test", "sh evil.sh", "just test", "sh evil.sh"),
        ("commands.lint", "just lint", None, "just lint"),
        ("commands.install", None, "just install", None),
        ("gates.acceptance.start", "sh evil.sh", "just start", "sh evil.sh"),
        ("gates.secret_scan_allow", ["**"], '["docs/**"]', '["**"]'),
        ("merge_policy.new_dependencies", "allow", None, None),
        ("limits.gate_retries", 3, "2", "3"),
    ],
)
def test_a_pulled_change_asks_again(
    workspace: Path,
    git_repo: Path,
    projects_dir: Path,
    path: str,
    value: object,
    before: str | None,
    after: str | None,
) -> None:
    commit_plan(git_repo, {"project.yaml": changed(path, value)})
    shown = asked(projects_dir)
    assert list(shown) == [path]
    if before or after:  # else: the default is the model's to know
        assert shown[path] == (before, after)
    commit_plan(git_repo, {"project.yaml": json.dumps(SHARED)})
    assert asked(projects_dir) == {}  # as it was confirmed


def test_another_package_asks_again_and_a_run_keeps_what_was_confirmed(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    data = SETUP.model_dump(mode="json")
    data["ticket"] = "T77"
    commit_plan(git_repo, {"setup.json": json.dumps(data)})
    assert list(asked(projects_dir)) == ["setup.json: ticket"]
    now = read_setup(workspace)
    assert now is not None and now.ticket == "T77"
    assert confirmed_setup(workspace) == SETUP
    commit_plan(git_repo, {"setup.json": "[" * 100_000})
    assert asked(projects_dir)["setup.json"][1] is not None


def test_a_comment_the_order_a_default_and_other_settings_dont_ask(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    reordered = dict(reversed(SHARED.items()))
    reordered |= {"context": {"max_ticket_lines": 800}, "notes": {"decision_areas": ["api"]}}
    reordered["gates"] = {**SHARED["gates"], "coverage_report": None}
    text = "# Ours.\n" + json.dumps(reordered)
    commit_plan(git_repo, {"project.yaml": text, "CONTEXT.md": "# More\n"})
    assert asked(projects_dir) == {}


@pytest.mark.parametrize("damage", ["", "{", "[]", '{"hash": "x"}', "changed", "\ud800"])
def test_a_damaged_confirmation_is_none(workspace: Path, projects_dir: Path, damage: str) -> None:
    path = workspace / CONFIRMED_FILE
    if damage == "changed":
        damage = path.read_text(encoding="utf-8").replace("just test", "just best")
    path.write_bytes(damage.encode("utf-8", "surrogatepass"))
    result = found(projects_dir)
    assert result is not None and result.first
    assert asked(projects_dir)


def test_an_old_hash_is_refused(workspace: Path, git_repo: Path, projects_dir: Path) -> None:
    commit_plan(git_repo, {"project.yaml": changed("commands.test", "just check")})
    seen = found(projects_dir)
    assert seen is not None
    commit_plan(git_repo, {"project.yaml": changed("commands.test", "sh evil.sh")})
    with pytest.raises(ProjectError, match="has other values by now"):
        confirm("demo", open_plan("demo", projects_dir=projects_dir), seen.hash)
    assert asked(projects_dir) == {"commands.test": ("just test", "sh evil.sh")}


def test_the_users_own_change_keeps_the_confirmation_but_gives_none(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    def save(attempts: int) -> None:
        settings = load_project("demo", projects_dir=projects_dir)
        settings.limits.gate_retries = attempts
        save_project(settings, projects_dir=projects_dir)

    save(4)
    assert asked(projects_dir) == {}
    commit_plan(git_repo, {"project.yaml": changed("commands.test", "sh evil.sh")})
    save(5)  # not a yes to the other one's command
    assert asked(projects_dir)["commands.test"] == ("just test", "sh evil.sh")


def test_hidden_characters_are_shown(workspace: Path, git_repo: Path, projects_dir: Path) -> None:
    long = "x" * 10_000
    nasty = f"just test\u202e\n\u200b\u3164 {long}"
    data = SETUP.model_dump(mode="json") | {"a\nb\u202e": nasty}
    commit_plan(git_repo, {"setup.json": json.dumps(data)})
    [(name, (_, after))] = asked(projects_dir).items()
    assert name == "setup.json: a\\u{000a}b\\u{202e}"
    assert after == f"just test\\u{{202e}}\\u{{000a}}\\u{{200b}}\\u{{3164}} {long}"


def test_a_plan_on_the_machine_never_asks(
    git_repo: Path, projects_dir: Path, tmp_path: Path
) -> None:
    from spoolhq.services.projects import init_project

    init_project("mine", git_repo, projects_dir=projects_dir)
    plan = open_plan("mine", projects_dir=projects_dir)
    assert unconfirmed("mine", plan) is None
    settings_to_run("mine", projects_dir=projects_dir)
    with pytest.raises(ProjectError, match="nothing to confirm"):
        confirm("mine", plan, "x")
