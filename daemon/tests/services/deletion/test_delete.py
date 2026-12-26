"""services/deletion: what goes, what stays, and what happens when something can't go."""

import os
import sys
from pathlib import Path

import pytest

from spoolhq.services.deletion import (
    Deleted,
    check_repo,
    delete_leftovers,
    delete_project,
    report,
)
from spoolhq.services.deletion import delete as module
from spoolhq.services.git import kept_refs, remove_path
from spoolhq.services.projects import init_project, list_workspaces
from spoolhq.services.runs import RunLog, record_kept
from spoolhq.services.tickets import list_tickets
from tests.conftest import run_git
from tests.services.deletion.conftest import Demo, snapshot

posix_only = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="POSIX permissions"
)


def delete(demo: Demo, *, delete_repo: bool = False) -> Deleted:
    return delete_project("demo", demo.folders, delete_repo=delete_repo, close=lambda: None)


def assert_gone(demo: Demo, gate_caches: Path) -> None:
    assert list(demo.folders.projects_dir.iterdir()) == []
    assert not (demo.folders.worktrees_dir / "demo").exists()
    assert not (gate_caches / "demo").exists()


def test_spoolhqs_data_goes_and_the_repository_stays_as_it_was(
    demo: Demo, gate_caches: Path
) -> None:
    outcome = delete(demo)
    assert outcome.left == []
    assert outcome.deleted == [
        str(demo.folders.worktrees_dir / "demo" / "T02"),
        "branch feat/T02-work",
        "branch feat/T03-work",
        str(demo.workspace),
        str(gate_caches / "demo"),
        str(demo.folders.worktrees_dir / "demo"),
    ]
    assert_gone(demo, gate_caches)
    assert (gate_caches / "other").is_dir()
    assert snapshot(demo.repo) == demo.before


def test_the_run_log_is_closed_after_the_worktrees_and_before_the_workspace(demo: Demo) -> None:
    seen = []

    def close() -> None:
        seen.append((demo.workspace.is_dir(), (demo.folders.worktrees_dir / "demo/T02").exists()))

    delete_project("demo", demo.folders, delete_repo=False, close=close)
    assert seen == [(True, False)]


def test_a_new_project_with_the_same_name_starts_empty(demo: Demo, gate_caches: Path) -> None:
    delete(demo)
    workspace = init_project("demo", demo.repo, projects_dir=demo.folders.projects_dir).path
    listing = list_tickets("demo", projects_dir=demo.folders.projects_dir)
    assert (listing.tickets, listing.invalid) == ([], [])
    with RunLog(workspace, daemon_instance="test") as log:
        assert (log.list_runs(), log.last_event_id()) == ([], 0)
    assert not (gate_caches / "demo").exists()


def test_another_project_in_the_same_repository_keeps_its_branches(demo: Demo) -> None:
    init_project("second", demo.repo, projects_dir=demo.folders.projects_dir)
    delete(demo)
    branches = run_git(demo.repo, "branch", "--format=%(refname:short)").split()
    assert "feat/T02-work" not in branches  # its worktree was demo's
    assert "feat/T03-work" in branches  # may be the other project's


def keep(demo: Demo) -> dict[str, str]:
    """Kept work of ``demo``'s run 1 and, on the same repository, of another project."""
    main = run_git(demo.repo, "rev-parse", "main").strip()
    refs = {f"refs/spoolhq/kept/{name}": main for name in ("T02/1", "T02/7")}
    for ref, commit in refs.items():
        run_git(demo.repo, "update-ref", ref, commit)
    with RunLog(demo.workspace, daemon_instance="test") as log:
        record_kept(log, 1, "refs/spoolhq/kept/T02/1", main, 1, "cancelled")
    return refs


def test_kept_work_goes_with_the_project(demo: Demo) -> None:
    refs = keep(demo)
    assert report("demo", demo.folders).kept == 2
    outcome = delete(demo)
    assert set(refs) <= set(outcome.deleted) and outcome.left == []
    assert kept_refs(demo.repo) == {}


def test_another_projects_kept_work_stays(demo: Demo) -> None:
    keep(demo)
    init_project("second", demo.repo, projects_dir=demo.folders.projects_dir)
    assert report("demo", demo.folders).kept == 1
    delete(demo)
    assert list(kept_refs(demo.repo)) == ["refs/spoolhq/kept/T02/7"]


def test_links_are_removed_and_never_followed(demo: Demo, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    (demo.workspace / "link").symlink_to(outside, target_is_directory=True)
    # In the place of a worktree, a link to the user's own.
    (demo.folders.worktrees_dir / "demo" / "T05").symlink_to(tmp_path / "side")
    assert delete(demo).left == []
    assert (outside / "keep.txt").exists()
    assert (tmp_path / "side" / "app.py").exists()
    assert snapshot(demo.repo) == demo.before


def test_a_linked_worktrees_folder_is_left_and_named(demo: Demo, tmp_path: Path) -> None:
    root = demo.folders.worktrees_dir / "demo"
    root.rename(tmp_path / "moved")
    root.symlink_to(tmp_path / "moved")
    assert delete(demo).left == [str(root)]
    assert root.is_symlink()
    assert (tmp_path / "moved" / "T02" / "app.py").exists()


@pytest.mark.parametrize("empty", [False, True])
def test_a_junction_as_worktrees_folder_is_left_and_named(
    demo: Demo, monkeypatch: pytest.MonkeyPatch, empty: bool
) -> None:
    root = demo.folders.worktrees_dir / "demo"
    if empty:  # rmdir would succeed, as it does on a link on Windows
        demo.manager.teardown("T02", delete_branch=False)
        assert list(root.iterdir()) == []
    monkeypatch.setattr(Path, "is_junction", lambda path: path == root)
    assert report("demo", demo.folders).worktrees == 0
    assert delete(demo).left == [str(root)]
    assert root.is_dir()
    assert (root / "T02" / "app.py").exists() != empty


def test_the_repository_goes_too_when_asked(demo: Demo, tmp_path: Path, gate_caches: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    (demo.repo / "link").symlink_to(outside)
    check_repo("demo", demo.folders, "demo")
    outcome = delete(demo, delete_repo=True)
    assert (outcome.left, outcome.deleted[-1]) == ([], str(demo.repo))
    assert not demo.repo.exists()
    assert outside.read_text(encoding="utf-8") == "keep"
    assert_gone(demo, gate_caches)


def test_the_repository_stays_when_a_new_project_uses_it_by_then(demo: Demo) -> None:
    def close() -> None:
        init_project("second", demo.repo, projects_dir=demo.folders.projects_dir)

    outcome = delete_project("demo", demo.folders, delete_repo=True, close=close)
    assert outcome.left == [str(demo.repo)]
    assert (demo.repo / "app.py").exists()


@posix_only
def test_what_cant_be_deleted_is_named_and_the_rest_goes(
    demo: Demo, gate_caches: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from spoolhq.services.git import remove

    locked = demo.workspace / "runs" / "locked"
    locked.mkdir()
    (locked / "stuck.txt").write_text("x", encoding="utf-8")
    (demo.workspace / "zz.txt").write_text("x", encoding="utf-8")
    locked.chmod(0o500)
    monkeypatch.setattr(remove, "_unlock", lambda path: False)  # as if it were root's
    outcome = delete(demo)
    [hidden] = demo.folders.projects_dir.iterdir()
    assert outcome.left == [str(hidden / "runs" / "locked" / "stuck.txt")]
    assert str(demo.workspace) not in outcome.deleted
    assert [path.name for path in hidden.iterdir()] == ["runs"]
    assert not (gate_caches / "demo").exists()
    assert list_workspaces(demo.folders.projects_dir) == []

    monkeypatch.undo()
    delete_leftovers(demo.folders)  # the next start tries again
    assert not hidden.exists()


def test_a_crash_after_the_rename_is_finished_at_the_next_start(
    demo: Demo, gate_caches: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(self: Deleted, path: Path, label: Path | None = None) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(module.Deleted, "tree", crash)
        with pytest.raises(KeyboardInterrupt):
            delete(demo)
    assert list_workspaces(demo.folders.projects_dir) == []
    assert (gate_caches / "demo").exists()
    delete_leftovers(demo.folders)
    assert_gone(demo, gate_caches)


def test_a_leftover_spares_a_new_project_of_that_name(demo: Demo, gate_caches: Path) -> None:
    hidden = demo.folders.projects_dir / ".demo.0123abcd.deleted"
    hidden.mkdir()
    (demo.folders.projects_dir / ".demo.x.deleted").mkdir()  # not a name SpoolHQ gives
    delete_leftovers(demo.folders)
    assert not hidden.exists()
    assert (demo.folders.projects_dir / ".demo.x.deleted").exists()
    assert demo.workspace.exists() and (gate_caches / "demo").exists()


@pytest.mark.parametrize("text", ["repo: [", "name: demo\n", "", "name: demo\nrepo: 'a\\0b'\n"])
def test_a_broken_project_yaml(demo: Demo, gate_caches: Path, text: str) -> None:
    (demo.workspace / "project.yaml").write_text(text, encoding="utf-8")
    assert delete(demo).left == []
    assert_gone(demo, gate_caches)
    assert (demo.repo / "notes.txt").exists()


def test_a_wrong_setting_still_finds_the_repositorys_branches(demo: Demo) -> None:
    path = demo.workspace / "project.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "nonsense: 1\n", encoding="utf-8")
    delete(demo)
    assert snapshot(demo.repo) == demo.before


def test_a_broken_run_log(demo: Demo, gate_caches: Path) -> None:
    (demo.workspace / ".spoolhq" / "state.db").write_bytes(b"not a database" * 100)
    assert delete(demo).left == []
    assert_gone(demo, gate_caches)


def test_a_repository_that_no_longer_exists(demo: Demo, gate_caches: Path) -> None:
    remove_path(demo.repo)  # git's object files are read-only, which stops rmtree on Windows
    assert delete(demo).left == []
    assert_gone(demo, gate_caches)
