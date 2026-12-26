"""services/git/repo.py: what is asked of git again, and what is not."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.git import is_branch_name
from spoolhq.services.git import repo as repo_module
from tests.conftest import run_git


def test_a_branch_name_git_accepted_is_not_asked_again(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, asked = repo_module.run_git, []

    def counted(args: Sequence[str], cwd: Path, **options: Any) -> Any:
        asked.append(args[-1])
        return real(args, cwd, **options)

    monkeypatch.setattr(repo_module, "run_git", counted)
    monkeypatch.setattr(repo_module, "_branch_names", set())
    run_git(git_repo, "switch", "--quiet", "--create", "topic")  # so @{-1} means "main"
    assert [is_branch_name(git_repo, "main") for _ in range(3)] == [True] * 3
    assert asked == ["main"]
    for name in ("main~1", "a..b", "@{-1}", "-x"):
        assert not is_branch_name(git_repo, name)
