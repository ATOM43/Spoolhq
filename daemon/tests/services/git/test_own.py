"""services/git/own.py: SpoolHQ's own commits reach the remote before local main moves,
against a local bare repository standing in for GitHub (T156)."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from spoolhq.services.git import (
    BranchMovedError,
    GitError,
    PushBlockedError,
    RepoNotReadyError,
    catch_up,
    commit_files,
    commit_on,
    direct,
    own,
    publish,
    remote,
    take_back,
)
from tests.conftest import (
    GITHUB_URL,
    commit_file,
    make_github_remote,
    push_elsewhere,
    run_git,
    set_identity,
    write_hook,
)

PATH = "tests/acceptance/T01.yaml"
GH006 = "error: GH006: Protected branch update failed for refs/heads/main."


def git(repo: Path, *args: str) -> str:
    return run_git(repo, *args).strip()


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "main")


def state(repo: Path) -> tuple[str, str, str]:
    """Local main, the checkout and the index."""
    return head(repo), run_git(repo, "status", "--porcelain", "-uall"), git(repo, "ls-files", "-s")


@pytest.fixture
def bare(git_repo: Path, tmp_path: Path, isolated_git: None) -> Path:
    set_identity(git_repo)
    return make_github_remote(git_repo, tmp_path / "remote.git")


@pytest.fixture
def mate(bare: Path) -> Callable[[str], str]:
    return lambda name: push_elsewhere(bare, bare.parent / "mate", name, f"add {name}")


def write(repo: Path, url: str | None = GITHUB_URL, *, before: Callable[[], object] = int) -> str:
    """Commit one file as SpoolHQ does; ``before`` runs between the fetch and the commit."""

    def commit(base: str | None) -> str | None:
        before()
        files = {PATH: b"ticket: T01\n"}
        return commit_files(repo, "main", files, "spool: x", base=base, remote=url, what="cases")

    sha = commit_on(repo, "main", url, commit, "cases")
    assert sha is not None
    return sha


def test_the_commit_is_on_the_remote_and_the_checkout_follows(git_repo: Path, bare: Path) -> None:
    before = head(git_repo)
    sha = write(git_repo)
    assert head(git_repo) == head(bare) == sha
    assert git(bare, "rev-parse", f"{sha}^") == before
    assert (git_repo / PATH).exists() and git(git_repo, "status", "--porcelain") == ""
    assert git(git_repo, "rev-parse", "refs/spoolhq/remote/main") == sha  # for a delivery


def test_local_main_behind_the_remote_is_fast_forwarded_first(
    git_repo: Path, bare: Path, mate: Callable[[str], str]
) -> None:
    theirs = mate("theirs.txt")
    sha = write(git_repo)
    assert head(git_repo) == head(bare) == sha and git(bare, "rev-parse", f"{sha}^") == theirs


def test_a_branch_that_is_not_checked_out_moves_too(git_repo: Path, bare: Path) -> None:
    run_git(git_repo, "checkout", "--quiet", "-b", "other")
    assert write(git_repo) == head(git_repo) == head(bare)
    assert not (git_repo / PATH).exists()


def test_the_users_commit_is_named_and_nothing_is_committed(git_repo: Path, bare: Path) -> None:
    remote_main = head(bare)
    # The message and the author SpoolHQ would use: neither says whose it is.
    mine = commit_file(git_repo, "mine.txt", "x\n", "spool: T01 acceptance cases")
    before = state(git_repo)
    expected = f"local main has commits that are not on {GITHUB_URL}; push or reset them first:\n"
    with pytest.raises(GitError, match=re.escape(f"{expected}  {mine[:7]} spool: T01")) as refused:
        write(git_repo)
    assert str(refused.value).endswith("push them once with git push")
    assert state(git_repo) == before and head(bare) == remote_main


def test_the_users_commit_between_the_fetch_and_the_push_stays_here(
    git_repo: Path, bare: Path
) -> None:
    remote_main = head(bare)
    with pytest.raises(GitError, match="my own work"):
        write(git_repo, before=lambda: commit_file(git_repo, "mine.txt", "x\n", "my own work"))
    assert head(bare) == remote_main
    # Also for a commit that was made on top of it.
    top = commit_file(git_repo, "top.txt", "x\n", "on top")
    for base in (remote_main, git(git_repo, "rev-parse", "main^")):
        with pytest.raises(BranchMovedError):
            publish(git_repo, GITHUB_URL, "main", top, base, "cases")
    assert head(bare) == remote_main


def test_a_remote_that_moved_once_is_tried_again(
    git_repo: Path, bare: Path, mate: Callable[[str], str]
) -> None:
    moved: list[str] = []
    sha = write(git_repo, before=lambda: moved or moved.append(mate("theirs.txt")))
    assert head(git_repo) == head(bare) == sha and git(bare, "rev-parse", f"{sha}^") == moved[0]


def test_a_remote_that_moved_three_times_gets_no_commit(
    git_repo: Path, bare: Path, mate: Callable[[str], str]
) -> None:
    moved: list[str] = []
    with pytest.raises(BranchMovedError, match="main moved 3 times while .* committing cases"):
        write(git_repo, before=lambda: moved.append(mate(f"theirs{len(moved)}.txt")))
    assert len(moved) == 3 and head(bare) == moved[-1]
    assert "spool: x" not in git(git_repo, "log", "--format=%s", "main", "refs/spoolhq/remote/main")
    assert git(git_repo, "status", "--porcelain") == ""


def refuse_by_hook(_repo: Path, bare: Path) -> str:
    write_hook(bare, "pre-receive", 'echo "policy: no" >&2\nexit 1')
    return rf"cannot push to {GITHUB_URL}: git push failed(?s:.*)policy: no"


def protect(_repo: Path, bare: Path) -> str:
    write_hook(bare, "pre-receive", f'echo "{GH006}" >&2\nexit 1')
    return (
        "^main is protected on GitHub, and SpoolHQ has to commit cases there. Allow your account "
        "to push to main, or remove the GitHub remote$"
    )


def go_offline(repo: Path, bare: Path) -> str:
    run_git(repo, "config", "--unset", f"url.{bare.as_posix()}.insteadOf")
    run_git(repo, "config", f"url.{(bare.parent / 'gone.git').as_posix()}.insteadOf", GITHUB_URL)
    return f"cannot (fetch main from|push to) {GITHUB_URL}: git (fetch|push) failed"


def push_elsewhere_only(repo: Path, _bare: Path) -> str:
    run_git(repo, "config", "remote.origin.url", GITHUB_URL)
    run_git(repo, "config", "remote.origin.pushurl", "DISABLED")
    return "This repo blocks pushing to acme/demo"


@pytest.mark.parametrize("late", [False, True], ids=["before", "after-the-fetch"])
@pytest.mark.parametrize("breaks", [refuse_by_hook, protect, go_offline, push_elsewhere_only])
def test_a_push_that_fails_changes_nothing_here(
    git_repo: Path, bare: Path, breaks: Callable[[Path, Path], str], late: bool
) -> None:
    before, there, messages = state(git_repo), head(bare), [""]
    calls: list[int] = []

    def once() -> None:
        calls.append(1)
        if late:
            messages[0] = breaks(git_repo, bare)

    if not late:
        messages[0] = breaks(git_repo, bare)
    with pytest.raises(GitError) as refused:
        write(git_repo, before=once)
    assert re.search(messages[0], str(refused.value))
    assert len(calls) <= 1  # no second attempt
    assert state(git_repo) == before and head(bare) == there
    assert git(git_repo, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_a_guard_is_found_before_anything_is_fetched(git_repo: Path, bare: Path) -> None:
    push_elsewhere_only(git_repo, bare)
    with pytest.raises(PushBlockedError):
        catch_up(git_repo, GITHUB_URL, "main")
    assert git(git_repo, "for-each-ref", "refs/spoolhq") == ""


def test_a_dirty_checkout_is_refused_before_the_push(
    git_repo: Path, bare: Path, mate: Callable[[str], str]
) -> None:
    (git_repo / "notes.txt").write_bytes(b"wip\n")
    before, there = state(git_repo), head(bare)
    with pytest.raises(RepoNotReadyError, match="uncommitted changes"):
        write(git_repo)
    assert state(git_repo) == before and head(bare) == there
    theirs = mate("theirs.txt")  # and the same when it is behind
    with pytest.raises(RepoNotReadyError, match="uncommitted changes"):
        write(git_repo)
    assert state(git_repo) == before and head(bare) == theirs


def test_a_checkout_that_gets_dirty_during_the_push_is_caught_up_later(
    git_repo: Path, bare: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = head(git_repo)

    def dirty(*args: object) -> None:
        publish(*args)  # type: ignore[arg-type]
        (git_repo / "notes.txt").write_bytes(b"wip\n")

    monkeypatch.setattr(direct, "publish", dirty)
    sha = write(git_repo)
    assert head(bare) == sha and head(git_repo) == before
    (git_repo / "notes.txt").unlink()
    assert catch_up(git_repo, GITHUB_URL, "main") == sha == head(git_repo)
    assert (git_repo / PATH).exists()


def test_a_crash_after_the_push_commits_nothing_twice(
    git_repo: Path, bare: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = head(git_repo)

    def crash(*_args: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(direct, "_follow", crash)
        with pytest.raises(KeyboardInterrupt):
            write(git_repo)
    sha = head(bare)
    assert head(git_repo) == before != sha

    def again(base: str | None) -> str | None:
        files = {PATH: b"ticket: T01\n"}
        return commit_files(git_repo, "main", files, "x", base=base, remote=GITHUB_URL)

    assert commit_on(git_repo, "main", GITHUB_URL, again, "cases") is None
    assert head(git_repo) == head(bare) == sha


def test_a_delivery_that_pushed_meanwhile_is_not_the_users_commit(
    git_repo: Path, bare: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = own.fetch

    def merged_meanwhile(repo: Path, url: str, branch: str) -> str:
        monkeypatch.setattr(own, "fetch", real)
        commit_file(git_repo, "ticket.py", "x\n", "T01: a ticket")
        run_git(git_repo, "push", "--quiet", GITHUB_URL, "main:main")
        return real(repo, url, branch)

    monkeypatch.setattr(own, "fetch", merged_meanwhile)
    assert write(git_repo) == head(bare) == head(git_repo)
    assert git(bare, "log", "-2", "--format=%s", "main").splitlines()[1] == "T01: a ticket"


def test_without_a_remote_nothing_is_fetched_or_pushed(
    git_repo: Path, bare: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    there = head(bare)

    def never(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the network was used")

    monkeypatch.setattr(own, "fetch", never)
    monkeypatch.setattr(remote, "_push", never)
    commit_file(git_repo, "mine.txt", "x\n", "my own work")
    assert write(git_repo, None) == head(git_repo)
    assert head(bare) == there


def test_taking_a_commit_back_leaves_its_files_untracked(git_repo: Path, bare: Path) -> None:
    before = head(git_repo)
    sha = commit_file(git_repo, "docs/a b.png", "x\n", "images")
    take_back(git_repo, "main", sha, ["docs/a b.png"])
    assert head(git_repo) == before
    assert git(git_repo, "status", "--porcelain", "-uall") == '?? "docs/a b.png"'
    with pytest.raises(GitError):  # main is somewhere else now
        take_back(git_repo, "main", sha, ["docs/a b.png"])
    assert head(git_repo) == before
