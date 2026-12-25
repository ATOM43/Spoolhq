"""services/deletion: the report, and every rule that keeps a repository."""

import shutil
from pathlib import Path

import pytest

import spoolhq
from spoolhq.services.deletion import DeletionRefused, check_repo, report
from spoolhq.services.deletion.report import folder_problem
from spoolhq.services.projects import init_project
from tests.conftest import commit_file, run_git, set_identity
from tests.services.deletion.conftest import Demo


def init(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    run_git(path, "init", "--quiet", "--initial-branch=main")
    set_identity(path)
    return path


def refused(demo: Demo, confirm_name: str | None = "demo") -> str:
    with pytest.raises(DeletionRefused) as caught:
        check_repo("demo", demo.folders, confirm_name)
    return str(caught.value)


def test_the_report_counts_what_would_be_lost(demo: Demo) -> None:
    found = report("demo", demo.folders)
    assert (found.workspace, found.repo) == (demo.workspace, demo.repo)
    assert (found.tickets, found.worktrees, found.repo_problem) == (1, 1, None)
    assert (found.uncommitted, found.has_remote, found.unpushed) == (1, False, None)


def test_the_report_counts_commits_no_remote_has(demo: Demo, tmp_path: Path) -> None:
    run_git(demo.repo, "init", "--quiet", "--bare", str(tmp_path / "remote.git"))
    run_git(demo.repo, "remote", "add", "origin", str(tmp_path / "remote.git"))
    run_git(demo.repo, "push", "--quiet", "origin", "main")
    found = report("demo", demo.folders)
    assert (found.has_remote, found.unpushed) == (True, 2)  # T02's and T03's
    commit_file(demo.repo, "more.py", "", "more")
    assert report("demo", demo.folders).unpushed == 3


def test_a_report_of_a_broken_project(demo: Demo) -> None:
    (demo.workspace / "project.yaml").write_text("repo: [", encoding="utf-8")
    found = report("demo", demo.folders)
    assert (found.repo, found.uncommitted, found.has_remote) == (None, None, False)
    assert found.repo_problem is not None and "settings have a problem" in found.repo_problem


def test_a_broken_run_log_keeps_the_repository(demo: Demo) -> None:
    (demo.workspace / ".spoolhq" / "state.db").write_bytes(b"not a database" * 100)
    assert "run log" in refused(demo)


@pytest.mark.parametrize("typed", [None, "", "Demo", "demo "])
def test_the_name_must_be_typed_exactly(demo: Demo, typed: str | None) -> None:
    assert "Type the project's name" in refused(demo, typed)


def test_a_symlink(demo: Demo, tmp_path: Path) -> None:
    link = tmp_path / "link"
    link.symlink_to(demo.repo)
    text = (demo.workspace / "project.yaml").read_text(encoding="utf-8")
    (demo.workspace / "project.yaml").write_text(
        text.replace(str(demo.repo), str(link)), encoding="utf-8"
    )
    assert "symlink" in refused(demo)


def test_only_a_whole_repository(demo: Demo, tmp_path: Path) -> None:
    sub = demo.repo / "packages"
    sub.mkdir()
    assert "only a part" in str(folder_problem("demo", sub, demo.folders))
    # The user's linked worktree: its history is in the main repository.
    assert "another folder" in str(folder_problem("demo", tmp_path / "side", demo.folders))


def test_folders_that_hold_something_else(
    demo: Demo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def problem(repo: Path) -> str:
        return str(folder_problem("demo", repo, demo.folders))

    user = init(tmp_path / "users" / "me")
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.setenv("USERPROFILE", str(user))
    assert "your home folder" in problem(user)
    assert "your home folder" in problem(init(user.parent))
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "elsewhere"))
    assert "SpoolHQ's home folder" in problem(init(demo.folders.home))
    assert "own folders" in problem(init(demo.folders.projects_dir / "other"))
    shutil.rmtree(demo.folders.home)
    code = init(tmp_path / "code")
    monkeypatch.setattr(spoolhq, "__file__", str(code / "daemon" / "__init__.py"))
    assert "SpoolHQ that is running" in problem(code)


def test_a_parent_of_the_projects_folder(demo: Demo) -> None:
    parent = init(demo.folders.projects_dir)
    assert "projects folder" in str(folder_problem("demo", parent, demo.folders))
    outer = init(demo.folders.projects_dir.parent)
    assert folder_problem("demo", outer, demo.folders) is not None


@pytest.mark.parametrize("where", ["same", "inside", "around", "worktree"])
def test_a_folder_another_project_uses(demo: Demo, tmp_path: Path, where: str) -> None:
    repo = {
        "same": demo.repo,
        "inside": demo.repo / "nested",
        "around": demo.repo,
        "worktree": tmp_path / "side",
    }[where]
    if where == "inside":
        commit_file(init(repo), "a.txt", "", "nested")
    init_project(
        "second",
        repo,
        projects_dir=demo.folders.projects_dir,
        branch="side" if where == "worktree" else "main",
    )
    if where == "around":
        inner = init(demo.repo / "nested")
        assert "Project second uses" in str(folder_problem("demo", inner, demo.folders))
    else:
        assert "Project second uses this folder" in refused(demo)


def test_another_projects_broken_settings(demo: Demo) -> None:
    other = demo.folders.projects_dir / "second"
    other.mkdir()
    (other / "project.yaml").write_text("repo: [", encoding="utf-8")
    assert "project second can't be read" in refused(demo)
