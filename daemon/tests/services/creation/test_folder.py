"""``look_at``: what a folder is, without changing or running anything in it."""

import json
import shlex
import sys
from pathlib import Path

import pytest

from spoolhq.services.creation import CreationError, Folder, look_at
from spoolhq.services.creation.folder import free_name
from spoolhq.services.projects import init_project
from tests.conftest import commit_file, run_git, set_identity
from tests.repo_plan import commit_plan, snapshot, ticket_text

PLAN = {
    "project.yaml": '{"commands": {"test": "just test"}}',
    "tickets/T01-greet.md": ticket_text("T01"),
    "tickets/T02-greet.md": ticket_text("T02", depends="T01"),
}


def at(path: Path | str, projects_dir: Path) -> Folder:
    return look_at(str(path), projects_dir=projects_dir, own_folders=[projects_dir])


def why(path: Path | str, projects_dir: Path) -> str:
    with pytest.raises(CreationError) as caught:
        at(path, projects_dir)
    assert caught.value.field == "repo_path"
    return caught.value.message


def test_a_missing_and_an_empty_folder_are_new(tmp_path: Path, projects_dir: Path) -> None:
    found = at(tmp_path / "My App", projects_dir)
    assert (found.kind, found.name) == ("new", "my-app")
    assert found.path == str((tmp_path / "My App").resolve())
    (tmp_path / "My App").mkdir()
    assert at(tmp_path / "My App", projects_dir) == found


def test_files_without_a_commit_are_no_git(tmp_path: Path, projects_dir: Path) -> None:
    folder = tmp_path / "files"
    folder.mkdir()
    run_git(folder, "init", "--quiet")
    assert at(folder, projects_dir).kind == "no_git"  # only .git
    (folder / "a.txt").write_text("x", encoding="utf-8")
    assert at(folder, projects_dir).kind == "no_git"
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "a.txt").write_text("x", encoding="utf-8")
    assert at(plain, projects_dir).kind == "no_git"


def test_code(git_repo: Path, projects_dir: Path) -> None:
    set_identity(git_repo)
    commit_file(git_repo, "justfile", "test:\n\ttrue\n", "just")
    found = at(git_repo, projects_dir)
    assert (found.kind, found.plan) == ("code", None)
    assert found.code is not None
    assert (found.code.branch, found.code.commands.test) == ("main", "just test")


def test_a_plan_with_its_tickets(git_repo: Path, projects_dir: Path) -> None:
    set_identity(git_repo)
    commit_plan(git_repo, PLAN)
    run_git(git_repo, "tag", "ticket/T01")
    found = at(git_repo, projects_dir)
    assert (found.kind, found.code) == ("plan", None)
    assert found.plan is not None
    assert (found.plan.branch, found.plan.tickets, found.plan.done) == ("main", 2, 1)
    assert (found.plan.problem, found.plan.dirty) == (None, [])
    (git_repo / "mine.txt").write_text("x", encoding="utf-8")
    dirty = at(git_repo, projects_dir).plan
    assert dirty is not None and (dirty.problem, dirty.dirty) == (None, ["?? mine.txt"])


@pytest.mark.parametrize(
    "broken",
    [
        {"project.yaml": "agents: {}\n"},
        {"project.yaml": "name: [\n"},
        {"tickets/T01-greet.md": "no front matter\n"},
    ],
    ids=["machine-only", "not-yaml", "ticket"],
)
def test_a_broken_plan_says_why(git_repo: Path, projects_dir: Path, broken: dict[str, str]) -> None:
    set_identity(git_repo)
    commit_plan(git_repo, {**PLAN, **broken})
    found = at(git_repo, projects_dir)
    assert found.kind == "plan" and found.plan is not None
    if "project.yaml" in broken:
        assert found.plan.problem


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        (None, None),
        ("https://user:s3cret@github.com/o/r.git", "https://github.com/o/r.git"),
        ("https://user:s3cret@gitlab.com/o/r.git", None),
    ],
    ids=["none", "login", "not-github"],
)
def test_a_plan_with_its_origin(
    git_repo: Path, projects_dir: Path, url: str | None, origin: str | None
) -> None:
    set_identity(git_repo)
    commit_plan(git_repo, PLAN)
    if url is not None:
        run_git(git_repo, "remote", "add", "origin", url)
    plan = at(git_repo, projects_dir).plan
    assert plan is not None and (plan.origin, plan.origin_push_blocked) == (origin, False)


def test_a_plan_on_another_branch_is_code(git_repo: Path, projects_dir: Path) -> None:
    set_identity(git_repo)
    run_git(git_repo, "checkout", "--quiet", "-b", "planned")
    commit_plan(git_repo, PLAN)
    run_git(git_repo, "checkout", "--quiet", "main")
    assert at(git_repo, projects_dir).kind == "code"


def test_a_folder_with_projects_however_it_is_spelled(
    git_repo: Path, projects_dir: Path, tmp_path: Path, symlinks: None
) -> None:
    init_project("two", git_repo, projects_dir=projects_dir)
    init_project("one", git_repo, projects_dir=projects_dir)
    (tmp_path / "parent-link").symlink_to(tmp_path, target_is_directory=True)
    spellings: list[Path | str] = [
        git_repo,
        f"{tmp_path}/x/../repo",
        tmp_path / "parent-link" / "repo",
    ]
    for spelled in spellings:
        found = at(spelled, projects_dir)
        assert (found.kind, found.projects) == ("project", ["one", "two"])


def test_a_project_whose_folder_is_gone_is_passed_over(
    git_repo: Path, projects_dir: Path, tmp_path: Path
) -> None:
    init_project("demo", git_repo, projects_dir=projects_dir)
    git_repo.rename(tmp_path / "moved")
    assert at(git_repo, projects_dir).kind == "new"
    assert at(tmp_path / "moved", projects_dir).kind == "code"


def test_a_subfolder_names_its_repository(git_repo: Path, projects_dir: Path) -> None:
    folder = git_repo / "src" / "pkg"
    folder.mkdir(parents=True)
    (folder / "a.py").write_text("", encoding="utf-8")
    found = at(folder, projects_dir)
    assert (found.kind, found.root) == ("inside", str(git_repo.resolve()))


def test_a_repository_of_the_home_folder_is_none(
    tmp_path: Path, projects_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    house = tmp_path / "house"
    (house / "code").mkdir(parents=True)
    (house / "code" / "a.py").write_text("", encoding="utf-8")
    run_git(house, "init", "--quiet")
    monkeypatch.setattr(Path, "home", lambda: house)
    assert at(house / "code", projects_dir).kind == "no_git"
    assert "not the home folder itself" in why(house, projects_dir)


def test_unsafe_paths_and_files_stay_refused(
    git_repo: Path, projects_dir: Path, tmp_path: Path, symlinks: None
) -> None:
    (tmp_path / "link").symlink_to(git_repo, target_is_directory=True)
    (tmp_path / "file").write_text("x", encoding="utf-8")
    assert "symlink" in why(tmp_path / "link", projects_dir)
    assert why("code", projects_dir) == "Use an absolute path"
    assert "SpoolHQ's own folders" in why(projects_dir / "demo", projects_dir)
    assert why(tmp_path / "file", projects_dir) == "Not a folder"


def test_a_detached_head_is_refused(git_repo: Path, projects_dir: Path) -> None:
    run_git(git_repo, "checkout", "--quiet", "--detach")
    assert why(git_repo, projects_dir)


@pytest.mark.integration
@pytest.mark.parametrize("planned", [False, True], ids=["code", "plan"])
def test_looking_runs_and_changes_nothing(
    git_repo: Path, projects_dir: Path, tmp_path: Path, planned: bool
) -> None:
    """The config of a copied repository names programs; ``git status`` would run them."""
    set_identity(git_repo)
    commit_file(git_repo, ".gitattributes", "*.txt filter=evil\n", "attributes")
    commit_file(git_repo, "a.txt", "one\n", "text")
    if planned:
        commit_plan(git_repo, PLAN)
    mark = tmp_path / "ran"
    program = shlex.join(
        [Path(sys.executable).as_posix(), "-c", f"open({json.dumps(mark.as_posix())}, 'w')"]
    )
    for key in ("filter.evil.clean", "filter.evil.smudge", "filter.evil.process", "core.fsmonitor"):
        run_git(git_repo, "config", key, program)
    (git_repo / "a.txt").write_text("two\n", encoding="utf-8")
    before = snapshot(git_repo)
    assert at(git_repo, projects_dir).kind == ("plan" if planned else "code")
    assert not mark.exists()
    assert snapshot(git_repo) == before
    assert not projects_dir.exists()


def test_free_names(projects_dir: Path) -> None:
    assert free_name("My App", projects_dir) == "my-app"
    assert free_name("2048", projects_dir) == "project"
    assert free_name("-- ü --", projects_dir)[0].isalpha()
    for taken in ("my-app", "my-app-2", "a" * 40):
        (projects_dir / taken).mkdir(parents=True)
    assert free_name("My App", projects_dir) == "my-app-3"
    assert free_name("a" * 60, projects_dir) == "a" * 38 + "-2"
