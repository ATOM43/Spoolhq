"""The end of a temporary worktree where the system releases its folder late."""

import logging
from pathlib import Path

import pytest

from spoolhq.services.git import detached, detached_worktree
from tests.conftest import patch_module, run_git

pytestmark = pytest.mark.integration


class Removal:
    """Removing the worktree fails ``failures`` times; the clock only moves by sleeping."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
        self.failures = self.calls = 0
        self.now = 100.0
        self.remove = detached._remove_worktree
        monkeypatch.setattr(detached, "_remove_worktree", self)
        patch_module(monkeypatch, detached, "sys", platform=platform)
        patch_module(monkeypatch, detached, "time", monotonic=lambda: self.now, sleep=self.sleep)

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def __call__(self, repo: Path, path: Path) -> None:
        self.calls += 1
        if self.failures:
            self.failures -= 1
            raise PermissionError(13, "The process cannot access the file", str(path))
        self.remove(repo, path)


def test_a_folder_that_is_released_late_is_removed(
    wt_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    removal = Removal(monkeypatch, "win32")
    path = tmp_path / "worktrees" / "demo" / "T00"
    with caplog.at_level(logging.WARNING), detached_worktree(wt_repo, path, "main"):
        removal.failures, removal.calls = 2, 0
    assert removal.calls == 3
    assert not path.parent.exists()
    assert run_git(wt_repo, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert not caplog.records


@pytest.mark.parametrize(("platform", "waits"), [("win32", True), ("linux", False)])
def test_a_folder_that_is_never_released_is_given_up(
    wt_repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    platform: str,
    waits: bool,
) -> None:
    removal = Removal(monkeypatch, platform)
    path = tmp_path / "worktrees" / "demo" / "T00"
    with caplog.at_level(logging.WARNING), detached_worktree(wt_repo, path, "main"):
        removal.failures, removal.calls = 1000, 0
    assert (removal.calls > 1) is waits
    assert removal.now - 100 == pytest.approx(5 if waits else 0, abs=0.2)
    assert [record.getMessage() for record in caplog.records] == [
        "couldn't remove a temporary worktree"
    ]
