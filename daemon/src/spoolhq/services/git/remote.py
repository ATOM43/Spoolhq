"""Remote mechanics: fetch the default branch, compare it with the local one, push.

Every call goes through ``run_git`` with the user's own credential helper or SSH agent;
SpoolHQ never puts credentials into a URL, argv or git config, and hooks stay disabled.
A fetched branch is stored as ``refs/spoolhq/remote/<branch>`` in the main repository,
and the remote's ticket tags as ``refs/spoolhq/tags/<id>``, so neither the user's remotes,
their remote-tracking branches nor their tags change. Pushes are
plain pushes: never ``--force``. Pushing by URL would skip the user's ``pushurl``, so every
write to a remote goes through ``_push``, which refuses a guarded one (``push_guard``).
Plain values in and out. See ``docs/github.md``.
"""

import re
from collections.abc import Sequence
from dataclasses import replace
from enum import StrEnum
from pathlib import Path

from spoolhq.services.git.runner import GitError, GitResult, command_error, run_git

NETWORK_TIMEOUT_S = 300.0
LOOK_TIMEOUT_S = 30.0
"""For a look at the remote that a person waits for."""
LISTED_COMMITS = 20
REMOTE_REF_PREFIX = "refs/spoolhq/remote/"
REMOTE_TAGS = "refs/spoolhq/tags/"

# GitHub's rules: an owner is 1-39 letters, digits or hyphens, not starting with a
# hyphen; a repository is 1-100 letters, digits, '.', '_' or '-', not starting with
# '-' or '.'.
_GITHUB_OWNER = r"(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})"
_GITHUB_REPO = r"(?P<repo>[A-Za-z0-9_][A-Za-z0-9._-]{0,99}?)"
GITHUB_HTTPS_RE = re.compile(rf"https://github\.com/{_GITHUB_OWNER}/{_GITHUB_REPO}(?:\.git)?")
GITHUB_SSH_RE = re.compile(rf"git@github\.com:{_GITHUB_OWNER}/{_GITHUB_REPO}\.git")
# The other spellings git accepts for a github.com repository, with or without a login.
_GITHUB_PREFIX_RE = re.compile(
    r"^(?:(?:https?|ssh|git)://(?:[^/]*@)?(?:www\.|ssh\.)?github\.com(?::\d+)?/"
    r"|(?:[^/:]*@)?github\.com:)/*",
    re.IGNORECASE,
)
_REMOTE_URL_KEYS = r"^remote\..*\.(url|pushurl)$"
# GitHub's refusals for a protected branch (GH006) or a ruleset (GH013).
_PROTECTED_RE = re.compile(r"GH006|GH013|protected branch hook declined|repository rule violations")
# `git push --porcelain` flags a ref git refused because the remote has moved on.
_MOVED_RE = re.compile(r"\[rejected\] \((?:fetch first|non-fast-forward)\)")
# Its flag for any ref that the remote, or git itself, refused. A lost answer is a
# `[remote failure]` instead.
_REFUSED_RE = re.compile(r"^!\t[^\t]*\t\[(?:remote )?rejected\]", re.MULTILINE)


class PushBlockedError(GitError):
    """The user's ``pushurl`` says not to push to this GitHub repository."""


class RemoteError(GitError):
    """A command on the remote failed, and not because the remote said no to a push: no network,
    or no permission. git ends the same way for both."""


class PushResult(StrEnum):
    PUSHED = "pushed"
    MOVED = "moved"
    """Rejected because the remote branch has commits the push doesn't contain."""


def github_repo(url: str) -> str:
    """``owner/repo`` of a GitHub HTTPS or SSH URL; ValueError for anything else."""
    for pattern in (GITHUB_HTTPS_RE, GITHUB_SSH_RE):
        if match := pattern.fullmatch(url):
            return f"{match['owner']}/{match['repo']}"
    raise ValueError(f"not a GitHub URL: {url}")


def _same_repo_key(url: str) -> str | None:
    """Lowercase ``owner/repo`` of any spelling of a GitHub URL, else None. Looser than
    ``github_repo`` so a guard isn't missed over a login, a port or a trailing slash."""
    try:
        path = _GITHUB_PREFIX_RE.sub("https://github.com/", url).rstrip("/")
        return github_repo(path).lower()
    except ValueError:
        return None


def push_guard(repo: Path, remote_url: str) -> str | None:
    """The name of a remote in ``repo`` for the same GitHub repository as ``remote_url``
    whose ``pushurl`` values all point elsewhere (``DISABLED``, empty, another repository),
    or None. GitError when the config can't be read: never taken for "no guard"."""
    # The raw values: `git remote get-url` would apply `insteadOf`.
    result = run_git(["config", "--null", "--get-regexp", _REMOTE_URL_KEYS], repo)
    if result.returncode == 1:  # no key matches
        return None
    values: dict[str, dict[str, list[str]]] = {}
    for entry in result.check().stdout.split("\0")[:-1]:
        key, _, value = entry.partition("\n")
        name, _, kind = key.removeprefix("remote.").rpartition(".")
        values.setdefault(name, {"url": [], "pushurl": []})[kind].append(value)
    target = github_repo(remote_url).lower()
    for name, urls in values.items():
        if target not in map(_same_repo_key, urls["url"]):
            continue
        if urls["pushurl"] and target not in map(_same_repo_key, urls["pushurl"]):
            return name
    return None


def check_push(repo: Path, url: str) -> None:
    """PushBlockedError when ``repo`` guards ``url``. Names no URL: one can hold a login."""
    name = push_guard(repo, url)
    if name is not None:
        raise PushBlockedError(
            f'This repo blocks pushing to {github_repo(url)}: remote "{name}" has a different '
            "push URL. Leave the GitHub remote empty, or change that push URL."
        )


def remote_ref(branch: str) -> str:
    """Where ``fetch`` stores the remote's ``branch`` in the local repository."""
    return f"{REMOTE_REF_PREFIX}{branch}"


def _as_remote(error: GitError) -> RemoteError:
    return RemoteError(
        str(error), command=error.command, returncode=error.returncode, stderr=error.stderr
    )


def _remote(args: Sequence[str], repo: Path, *, timeout: float = NETWORK_TIMEOUT_S) -> GitResult:
    try:
        return run_git(args, repo, timeout=timeout, remote=True)
    except GitError as exc:  # no answer in time
        raise _as_remote(exc) from exc


def fetch(repo: Path, url: str, branch: str) -> str:
    """Fetch ``branch`` from ``url`` into ``remote_ref(branch)``, and its ticket tags into
    ``REMOTE_TAGS``, where those that the remote no longer has go; the branch's commit."""
    ref = remote_ref(branch)
    refspecs = [f"+refs/heads/{branch}:{ref}", f"+refs/tags/ticket/*:{REMOTE_TAGS}*"]
    # --prune only looks at the refspecs' own targets; the user's fetch.pruneTags would add
    # their tags to it.
    options = ["--quiet", "--no-tags", "--prune", "--no-prune-tags"]
    args = ["fetch", *options, "--", url, *refspecs]
    result = _remote(args, repo)
    if result.returncode != 0:
        raise _as_remote(command_error(result))
    return run_git(["rev-parse", "--verify", f"{ref}^{{commit}}"], repo).check().stdout.strip()


def unpushed(repo: Path, branch: str) -> list[str]:
    """``<short sha> <subject>`` of each local ``branch`` commit the fetched remote branch
    lacks, newest first, at most ``LISTED_COMMITS`` (call ``fetch`` first)."""
    out = run_git(
        [
            "log",
            f"--max-count={LISTED_COMMITS}",
            "--format=%h %s",
            f"{remote_ref(branch)}..refs/heads/{branch}",
        ],
        repo,
    ).check()
    return out.stdout.splitlines()


def _push(repo: Path, url: str, *refspecs: str, option: str = "--quiet") -> GitResult:
    """The one place SpoolHQ writes to a remote; PushBlockedError when it is guarded."""
    check_push(repo, url)
    # The user's push.followTags would send their own tags along.
    args = ["push", option, "--no-follow-tags", "--", url, *refspecs]
    return _remote(args, repo)


def push(repo: Path, url: str, commit: str, ref: str) -> PushResult:
    """``git push <url> <commit>:<ref>``, never forced. MOVED if the remote ref moved on;
    GitError (the trimmed git error) for any other refusal, RemoteError for a failure."""
    result = _push(repo, url, f"{commit}:{ref}", option="--porcelain")
    if result.returncode == 0:
        return PushResult.PUSHED
    if _MOVED_RE.search(result.stdout):
        return PushResult.MOVED
    raise _refusal(result)


def _refusal(result: GitResult) -> GitError:
    # The refusal reason ("[remote rejected] (pre-receive hook declined)") is on stdout.
    refused = [line.split("\t")[-1] for line in result.stdout.splitlines() if line[:1] == "!"]
    error = command_error(replace(result, stderr="\n".join([result.stderr.strip(), *refused])))
    return error if _REFUSED_RE.search(result.stdout) else _as_remote(error)


def remote_branch(repo: Path, url: str, branch: str) -> str | None:
    """The commit ``branch`` is at on the remote now; None when it isn't there."""
    result = _remote(["ls-remote", "--", url, f"refs/heads/{branch}"], repo)
    if result.returncode != 0:
        raise _as_remote(command_error(result))
    return result.stdout.split("\t")[0] or None


def has_branches(folder: Path, url: str) -> bool:
    """Whether the remote has any branch, asked from ``folder``, which needs no repository."""
    args = ["ls-remote", "--heads", "--", url]
    result = _remote(args, folder, timeout=LOOK_TIMEOUT_S)
    if result.returncode != 0:
        raise _as_remote(command_error(result))
    return bool(result.stdout.strip())


def pushed_to(repo: Path, branch: str, sha: str, base: str) -> None:
    """Remember that the remote's ``branch`` went from ``base`` to ``sha`` with our push.
    Refused when another fetch moved the ref: that one is newer."""
    run_git(["update-ref", remote_ref(branch), sha, base], repo)


def is_protected(error: GitError) -> bool:
    """Whether GitHub refused a ``push`` because of branch protection or a ruleset."""
    return _PROTECTED_RE.search(str(error)) is not None


def push_tags(repo: Path, url: str, tags: Sequence[str]) -> None:
    """Push ``ticket/<id>`` tags, never forced, and remember in ``REMOTE_TAGS`` those the
    remote has now. GitError when it refused one."""
    refs = [f"refs/tags/{tag}" for tag in tags]
    result = _push(repo, url, *(f"{ref}:{ref}" for ref in refs), option="--porcelain")
    for line in result.stdout.splitlines():
        flag, _, rest = line.partition("\t")
        ref = rest.partition(":")[0]
        if flag in ("*", "=") and ref in refs:  # new there, or there already
            kept = f"{REMOTE_TAGS}{ref.removeprefix('refs/tags/ticket/')}"
            run_git(["update-ref", kept, ref], repo).check()
    if result.returncode != 0:
        raise _refusal(result)


def delete_branch(repo: Path, url: str, branch: str) -> None:
    """Delete ``branch`` on the remote (a push of nothing to it)."""
    result = _push(repo, url, f":refs/heads/{branch}", option="--porcelain")
    if result.returncode != 0:
        raise _refusal(result)
