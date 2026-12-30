"""How SpoolHQ's own commits reach the remote's default branch: its plan (acceptance cases,
UI spec, reference images, a chosen template), not a ticket's work.

``commit_on`` is the way in: local main is made equal to the remote's first (``catch_up``,
which the delivery uses too), and the caller commits on top of that and pushes with
``publish`` before anything else counts as done. Whose a commit is never matters: only the
one just made is pushed, on top of a commit the remote has. Without a remote nothing is
fetched or pushed. See ``docs/github.md``.
"""

from collections.abc import Callable, Collection, Sequence
from pathlib import Path

from spoolhq.services.git.integrate import advance, is_ancestor, unstage
from spoolhq.services.git.remote import (
    PushResult,
    check_push,
    fetch,
    is_protected,
    push,
    remote_ref,
    unpushed,
)
from spoolhq.services.git.repo import branch_sha, default_branch_sha
from spoolhq.services.git.runner import GitError, run_git

TRIES = 3
PROTECTED = (
    "{branch} is protected on GitHub, and SpoolHQ has to commit {what} there. Allow your "
    "account to push to {branch}, or remove the GitHub remote"
)


class BranchMovedError(GitError):
    """The branch got another commit in the meantime; nothing was committed."""


def ahead_message(branch: str, remote: str, commits: list[str]) -> str:
    listed = "".join(f"\n  {line}" for line in commits)
    return (
        f"local {branch} has commits that are not on {remote}; push or reset them first:{listed}\n"
        "If they are SpoolHQ's own, push them once with git push"
    )


def catch_up(repo: Path, url: str, branch: str, *, besides: Collection[str] = ()) -> str:
    """Fetch ``branch`` and fast-forward the local one to it; the commit both are at now.

    Raises GitError for a guarded or unreachable remote and for local commits it lacks,
    RepoNotReadyError when the checkout can't follow (the untracked files ``besides`` don't
    count), BranchMovedError when the local branch moved meanwhile.
    """
    check_push(repo, url)
    # Before the fetch: what SpoolHQ pushes meanwhile must not look like the user's own.
    local = default_branch_sha(repo, branch)
    try:
        there = fetch(repo, url, branch)
    except GitError as exc:
        raise GitError(f"cannot fetch {branch} from {url}: {exc}") from exc
    if local == there:
        return there
    if not is_ancestor(repo, local, there):
        raise GitError(ahead_message(branch, url, unpushed(repo, branch)))
    if not advance(repo, branch, there, local, besides=besides):
        raise BranchMovedError(f"{branch} moved while SpoolHQ was fast-forwarding it; try again")
    return there


def commit_on[T](
    repo: Path,
    branch: str,
    remote: str | None,
    commit: Callable[[str | None], T],
    what: str,
    *,
    besides: Collection[str] = (),
) -> T:
    """``commit(base)`` with ``base`` the commit ``branch`` is at, after ``catch_up`` with a
    ``remote``; again, at most ``TRIES`` times, when it raises BranchMovedError."""
    for _ in range(TRIES):
        try:
            if remote is not None:
                base: str | None = catch_up(repo, remote, branch, besides=besides)
            else:
                base = branch_sha(repo, branch)
            return commit(base)
        except BranchMovedError:  # a ticket merged, or someone pushed
            continue
    raise BranchMovedError(
        f"{branch} moved {TRIES} times while SpoolHQ was committing {what}; try again"
    )


def publish(repo: Path, url: str, branch: str, sha: str, base: str, what: str) -> None:
    """Push SpoolHQ's commit ``sha``, made on ``base``, to the remote's ``branch``.

    Raises BranchMovedError when the remote moved or ``sha`` would bring other commits
    along, else GitError; then nothing was pushed.
    """
    parent = run_git(["rev-parse", "--verify", f"{sha}^"], repo).check().stdout.strip()
    if parent != base or not is_ancestor(repo, base, remote_ref(branch)):
        raise BranchMovedError(f"{branch} moved while SpoolHQ was committing {what}; try again")
    try:
        pushed = push(repo, url, sha, f"refs/heads/{branch}")
    except GitError as exc:
        if is_protected(exc):
            raise GitError(PROTECTED.format(branch=branch, what=what)) from exc
        raise GitError(f"cannot push to {url}: {exc}") from exc
    if pushed is PushResult.MOVED:
        raise BranchMovedError(f"{branch} moved on {url} while SpoolHQ was committing {what}")
    # A ticket's delivery that fetched before this push compares local main with this ref.
    # Refused when another fetch moved it: that one is newer.
    run_git(["update-ref", remote_ref(branch), sha, base], repo)


def take_back(repo: Path, branch: str, sha: str, paths: Sequence[str]) -> None:
    """Undo the commit ``sha`` that added ``paths`` in the checkout: they are untracked again.
    GitError when ``branch`` isn't at ``sha`` any more."""
    run_git(["update-ref", f"refs/heads/{branch}", f"{sha}^", sha], repo).check()
    unstage(repo, f"{sha}^", paths)
