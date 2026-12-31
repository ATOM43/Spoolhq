"""services/git/remote.py: fetch, compare, push, tags and branch deletion, against a
local bare repository standing in for GitHub."""

from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.git import (
    GitError,
    PushBlockedError,
    PushResult,
    RemoteError,
    delete_branch,
    fetch,
    github_repo,
    push,
    push_guard,
    remote_ref,
    runner,
    unpushed,
)
from spoolhq.services.git.remote import _refusal, push_tags, remote_branch
from spoolhq.services.git.runner import GitResult
from tests.conftest import (
    GITHUB_URL,
    commit_file,
    make_github_remote,
    patch_module,
    push_elsewhere,
    run_git,
    set_identity,
    write_hook,
)


def git(repo: Path, *args: str) -> str:
    return run_git(repo, *args).strip()


@pytest.fixture
def bare(git_repo: Path, tmp_path: Path, isolated_git: None) -> Path:
    set_identity(git_repo)
    return make_github_remote(git_repo, tmp_path / "remote.git")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/acme/demo", "acme/demo"),
        ("https://github.com/acme/demo.git", "acme/demo"),
        ("git@github.com:a-b/x.y_z.git", "a-b/x.y_z"),
    ],
)
def test_github_repo(url: str, expected: str) -> None:
    assert github_repo(url) == expected


@pytest.mark.parametrize("url", ["https://gitlab.com/a/b", "git@github.com:a/b", "../x.git"])
def test_github_repo_refuses_other_urls(url: str) -> None:
    with pytest.raises(ValueError, match="not a GitHub URL"):
        github_repo(url)


def test_fetch_stores_the_branch_under_spoolhq_refs(git_repo: Path, bare: Path) -> None:
    theirs = push_elsewhere(bare, bare.parent / "mate", "b.txt", "theirs")
    assert fetch(git_repo, GITHUB_URL, "main") == theirs
    assert git(git_repo, "rev-parse", remote_ref("main")) == theirs
    assert git(git_repo, "remote") == ""  # no remote was added
    assert git(git_repo, "rev-parse", "main") != theirs  # local main untouched


def test_unpushed_lists_local_commits(git_repo: Path, bare: Path) -> None:
    fetch(git_repo, GITHUB_URL, "main")
    assert unpushed(git_repo, "main") == []
    sha = commit_file(git_repo, "a.txt", "a\n", "mine, not pushed")
    assert unpushed(git_repo, "main") == [f"{sha[:7]} mine, not pushed"]


def test_push_a_commit_then_a_tag(git_repo: Path, bare: Path) -> None:
    sha = commit_file(git_repo, "a.txt", "a\n", "one")
    assert push(git_repo, GITHUB_URL, sha, "refs/heads/main") is PushResult.PUSHED
    assert git(bare, "rev-parse", "main") == sha
    git(git_repo, "tag", "ticket/T01", sha)
    push_tags(git_repo, GITHUB_URL, ["ticket/T01"])
    assert git(bare, "rev-parse", "refs/tags/ticket/T01") == sha


def test_a_push_behind_the_remote_is_moved_not_forced(git_repo: Path, bare: Path) -> None:
    theirs = push_elsewhere(bare, bare.parent / "mate", "b.txt", "theirs")
    mine = commit_file(git_repo, "a.txt", "a\n", "mine")
    assert push(git_repo, GITHUB_URL, mine, "refs/heads/main") is PushResult.MOVED
    assert git(bare, "rev-parse", "main") == theirs


def test_a_refused_push_raises_with_the_hook_output(git_repo: Path, bare: Path) -> None:
    write_hook(bare, "pre-receive", 'echo "policy: pushes to main are closed" >&2\nexit 1')
    sha = commit_file(git_repo, "a.txt", "a\n", "one")
    with pytest.raises(GitError) as caught:
        push(git_repo, GITHUB_URL, sha, "refs/heads/main")
    message = str(caught.value)
    assert "policy: pushes to main are closed" in message
    assert "pre-receive hook declined" in message


def test_delete_branch(git_repo: Path, bare: Path) -> None:
    sha = commit_file(git_repo, "a.txt", "a\n", "one")
    push(git_repo, GITHUB_URL, sha, "refs/heads/spoolhq/T01-x")
    delete_branch(git_repo, GITHUB_URL, "spoolhq/T01-x")
    assert run_git(bare, "branch", "--list", "spoolhq/T01-x").strip() == ""


def test_fetch_of_a_missing_branch_fails(git_repo: Path, bare: Path) -> None:
    with pytest.raises(GitError, match="git fetch failed"):
        fetch(git_repo, GITHUB_URL, "nope")


def _ssh_commands(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """Record the ``GIT_SSH_COMMAND`` each git call gets."""
    seen: list[str | None] = []
    real = runner.subprocess.run

    def spy(command: list[str], **kwargs: Any) -> Any:
        seen.append(kwargs["env"].get("GIT_SSH_COMMAND"))
        return real(command, **kwargs)

    patch_module(monkeypatch, runner, "subprocess", run=spy)
    return seen


@pytest.mark.parametrize("action", ["fetch", "push", "delete"])
def test_remote_calls_run_ssh_in_batch_mode(
    git_repo: Path, bare: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    monkeypatch.delenv("GIT_SSH", raising=False)
    sha = commit_file(git_repo, "a.txt", "a\n", "one")
    push(git_repo, GITHUB_URL, sha, "refs/heads/x")
    seen = _ssh_commands(monkeypatch)
    if action == "fetch":
        fetch(git_repo, GITHUB_URL, "main")
    elif action == "push":
        push(git_repo, GITHUB_URL, sha, "refs/heads/main")
    else:
        delete_branch(git_repo, GITHUB_URL, "x")
    assert runner.SSH_BATCH_COMMAND in seen


def test_a_users_own_ssh_command_is_kept_with_one_warning(
    git_repo: Path, bare: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(runner, "_ssh_warned", False)
    monkeypatch.setenv("GIT_SSH_COMMAND", "ssh -i mykey")
    seen = _ssh_commands(monkeypatch)
    fetch(git_repo, GITHUB_URL, "main")
    fetch(git_repo, GITHUB_URL, "main")
    assert runner.SSH_BATCH_COMMAND not in seen
    assert "ssh -i mykey" in seen
    warnings = [r for r in caplog.records if "passphrase prompt could hang" in r.message]
    assert len(warnings) == 1


def test_a_users_core_ssh_command_is_kept(
    git_repo: Path, bare: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    monkeypatch.delenv("GIT_SSH", raising=False)
    run_git(git_repo, "config", "core.sshCommand", "ssh -i mykey")
    seen = _ssh_commands(monkeypatch)
    fetch(git_repo, GITHUB_URL, "main")
    assert runner.SSH_BATCH_COMMAND not in seen


SAME_SSH = "git@github.com:acme/demo.git"


def add_remote(repo: Path, name: str, url: str, *pushurls: str) -> None:
    git(repo, "config", "--add", f"remote.{name}.url", url)
    for pushurl in pushurls:
        git(repo, "config", "--add", f"remote.{name}.pushurl", pushurl)


@pytest.mark.parametrize(
    ("remotes", "guard"),
    [
        ([], None),
        ([("origin", GITHUB_URL)], None),
        ([("origin", SAME_SSH)], None),
        ([("origin", GITHUB_URL, "DISABLED")], "origin"),
        ([("origin", GITHUB_URL, "")], "origin"),
        ([("origin", GITHUB_URL, "https://github.com/me/demo")], "origin"),
        ([("origin", GITHUB_URL, "git@github.com:Acme/Demo.git")], None),
        ([("origin", GITHUB_URL, "DISABLED", GITHUB_URL)], None),
        ([("origin", "https://github.com/other/x", "DISABLED")], None),
        ([("up.stream", GITHUB_URL, "no_push")], "up.stream"),
        ([("origin", GITHUB_URL), ("upstream", GITHUB_URL, "DISABLED")], "upstream"),
        # Other spellings git accepts: missing one would push past the guard.
        ([("origin", "https://user:s3cret@github.com/acme/demo.git", "DISABLED")], "origin"),
        ([("origin", "git@github.com:acme/demo", "DISABLED")], "origin"),
        ([("origin", "ssh://git@github.com/acme/demo.git", "DISABLED")], "origin"),
        ([("origin", "ssh://git@ssh.github.com:443/acme/demo.git", "DISABLED")], "origin"),
        ([("origin", "https://GitHub.com/acme/demo/", "DISABLED")], "origin"),
        ([("origin", GITHUB_URL, "https://user:s3cret@github.com/acme/demo.git")], None),
        ([("origin", GITHUB_URL, "https://evil.example/github.com/acme/demo")], "origin"),
        # The documented limit: an SSH host alias isn't known to be GitHub.
        ([("origin", "git@github-work:acme/demo.git", "DISABLED")], None),
        ([("origin", GITHUB_URL, "git@github-work:acme/demo.git")], "origin"),
    ],
)
def test_push_guard(
    git_repo: Path, isolated_git: None, remotes: list[tuple[str, ...]], guard: str | None
) -> None:
    for name, url, *pushurls in remotes:
        add_remote(git_repo, name, url, *pushurls)
    assert push_guard(git_repo, GITHUB_URL) == guard


def test_push_guard_ignores_instead_of(git_repo: Path, bare: Path) -> None:
    add_remote(git_repo, "origin", GITHUB_URL, "DISABLED")  # `bare` rewrites GITHUB_URL
    assert push_guard(git_repo, GITHUB_URL) == "origin"


def test_an_unreadable_config_is_an_error_not_no_guard(git_repo: Path) -> None:
    (git_repo / ".git" / "config").write_text("[remote\n", encoding="utf-8")
    with pytest.raises(GitError, match="git config failed"):
        push_guard(git_repo, GITHUB_URL)


@pytest.mark.parametrize("action", ["push", "tag", "delete"])
def test_every_write_refuses_a_guarded_remote(git_repo: Path, bare: Path, action: str) -> None:
    sha = commit_file(git_repo, "a.txt", "a\n", "one")
    push(git_repo, GITHUB_URL, sha, "refs/heads/x")
    git(git_repo, "tag", "ticket/T01", sha)
    before = git(bare, "for-each-ref")
    add_remote(git_repo, "origin", GITHUB_URL, "https://user:s3cret@github.com/me/demo")
    with pytest.raises(PushBlockedError) as caught:
        if action == "push":
            push(git_repo, GITHUB_URL, sha, "refs/heads/main")
        elif action == "tag":
            push_tags(git_repo, GITHUB_URL, ["ticket/T01"])
        else:
            delete_branch(git_repo, GITHUB_URL, "x")
    assert str(caught.value) == (
        'This repo blocks pushing to acme/demo: remote "origin" has a different push URL. '
        "Leave the GitHub remote empty, or change that push URL."
    )
    assert git(bare, "for-each-ref") == before


def test_a_login_in_a_url_git_prints_is_left_out_of_errors() -> None:
    result = runner.GitResult(("push",), 128, "", "fatal: no 'https://u:s3cret@github.com/a/b/'")
    error = runner.command_error(result)
    assert str(error) == "git push failed (exit 128): fatal: no 'https://github.com/a/b/'"
    assert "s3cret" not in error.stderr


def test_the_commit_a_remote_branch_is_at(git_repo: Path, bare: Path) -> None:
    assert remote_branch(git_repo, GITHUB_URL, "main") == run_git(bare, "rev-parse", "main").strip()
    assert remote_branch(git_repo, GITHUB_URL, "gone") is None


def test_only_a_failure_that_may_be_the_network_is_a_remote_error(
    git_repo: Path, bare: Path
) -> None:
    """T158: git says in its porcelain output what the remote refused, and a lost answer is no
    refusal."""
    write_hook(bare, "pre-receive", "exit 1")
    commit_file(git_repo, "a.txt", "a\n", "a")
    with pytest.raises(GitError) as refused:
        push(git_repo, GITHUB_URL, "HEAD", "refs/heads/main")
    assert not isinstance(refused.value, RemoteError)
    said = "!\tHEAD:refs/heads/main\t[remote failure] (remote failed to report status)\nDone\n"
    assert isinstance(_refusal(GitResult(("push",), 1, said, "")), RemoteError)
    bare.rename(bare.with_name("away.git"))
    for command in (
        lambda: fetch(git_repo, GITHUB_URL, "main"),
        lambda: push(git_repo, GITHUB_URL, "HEAD", "refs/heads/main"),
        lambda: delete_branch(git_repo, GITHUB_URL, "main"),
        lambda: remote_branch(git_repo, GITHUB_URL, "main"),
    ):
        with pytest.raises(RemoteError):
            command()
