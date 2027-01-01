"""Read-only checks on a project's main repository.

None of these changes the repository. ``ensure_clean`` and
``ensure_no_operation_in_progress`` guard every new worktree: SpoolHQ starts work only
from a repository with nothing uncommitted and no rebase or merge half done.
"""

from collections.abc import Collection
from pathlib import Path

from spoolhq.services.git.diffstat import parse_numstat
from spoolhq.services.git.naming import BRANCH_PREFIX
from spoolhq.services.git.runner import GitError, command_error, run_git
from spoolhq.services.git.sparse import PLAN_DIR

MAX_LISTED_CHANGES = 20

# git-path name -> the operation it means, checked in this order.
_OPERATION_PATHS = (
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),
    ("MERGE_HEAD", "merge"),
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
)


class RepoNotReadyError(GitError):
    """The main repository is not in a state SpoolHQ can start work from."""


class DirtyRepoError(RepoNotReadyError):
    """The repository has uncommitted changes or untracked files."""

    def __init__(self, message: str, files: str) -> None:
        super().__init__(message)
        self.files = files
        """The changes, a ``git status`` entry per line."""


class OperationInProgressError(RepoNotReadyError):
    """A rebase, merge, cherry-pick or revert is in progress."""


class MissingBranchError(GitError):
    """The project's default branch does not exist."""


def is_work_tree(repo: Path) -> bool:
    """True if ``repo`` is inside a git work tree (not a bare repository)."""
    result = run_git(["rev-parse", "--is-inside-work-tree"], repo)
    return result.returncode == 0 and result.stdout.strip() == "true"


def repo_root(folder: Path) -> Path | None:
    """The root of the repository ``folder`` is in; None when it is in none. GitError for a
    folder without a work tree (a bare repository, ``.git`` itself) and for someone else's."""
    inside = run_git(["rev-parse", "--is-inside-work-tree"], folder)
    if inside.returncode != 0 and "dubious ownership" not in inside.stderr:
        return None
    shown = run_git(["rev-parse", "--show-toplevel"], folder).check()
    return Path(shown.stdout.removesuffix("\n"))


def has_commit(repo: Path) -> bool:
    """Whether anything is checked out: ``HEAD`` is a commit."""
    return run_git(["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], repo).returncode == 0


def branch_sha(repo: Path, branch: str) -> str | None:
    """The commit of local branch ``branch``, or None if there is no such branch."""
    result = run_git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}"], repo)
    if result.returncode == 0:
        return result.stdout.strip()
    if result.returncode == 1:
        return None
    raise command_error(result)


_branch_names: set[str] = set()
"""Names git has accepted: that depends on the name alone, and every project load asks."""


def is_branch_name(repo: Path, name: str) -> bool:
    """True if ``name`` is a valid branch name, not a revision such as ``main~1``."""
    if name in _branch_names:
        return True
    result = run_git(["check-ref-format", "--branch", name], repo)
    # check-ref-format expands @{-1}; only a name that is itself valid counts.
    valid = result.returncode == 0 and result.stdout.strip() == name
    if valid:
        _branch_names.add(name)
    return valid


def has_local_branch(repo: Path, branch: str) -> bool:
    """True if ``repo`` has the local branch ``branch``.

    Raises GitError when git fails (a corrupt ref store), instead of "not found".
    """
    result = run_git(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], repo)
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    raise command_error(result)


def default_branch_sha(repo: Path, branch: str) -> str:
    """The commit the default branch points at; MissingBranchError if it doesn't exist."""
    sha = branch_sha(repo, branch)
    if sha is None:
        raise MissingBranchError(f"default branch {branch!r} not found in {repo}")
    return sha


def status_entries(repo: Path, *, untracked: str = "normal") -> list[str]:
    """``git status`` entries (``" M src/a.py"``, ``"?? notes.txt"``); ignored files excluded.
    ``untracked="all"`` lists each file of an untracked folder."""
    output = (
        run_git(["status", "--porcelain=v1", "-z", f"--untracked-files={untracked}"], repo)
        .check()
        .stdout
    )
    fields = output.split("\0")
    entries: list[str] = []
    index = 0
    while index < len(fields):
        field = fields[index]
        index += 1
        if not field:
            continue
        code, path = field[:2], field[3:]
        if code[0] in "RC" and index < len(fields):
            # A rename or copy is followed by its original path.
            path = f"{fields[index]} -> {path}"
            index += 1
        entries.append(f"{code} {path}")
    return entries


def ensure_clean(repo: Path, *, besides: Collection[str] = ()) -> None:
    """Raise DirtyRepoError if ``repo`` has tracked, staged or untracked (not ignored) changes.
    The untracked files ``besides`` don't count."""
    entries = status_entries(repo, untracked="all" if besides else "normal")
    entries = [entry for entry in entries if entry not in {f"?? {path}" for path in besides}]
    if not entries:
        return
    lines = [f"  {entry}" for entry in entries[:MAX_LISTED_CHANGES]]
    if len(entries) > MAX_LISTED_CHANGES:
        lines.append(f"  … and {len(entries) - MAX_LISTED_CHANGES} more")
    files = "\n".join(lines)
    raise DirtyRepoError(
        f"repo {repo} has uncommitted changes; commit or stash them first:\n{files}", files
    )


def operation_in_progress(repo: Path) -> str | None:
    """``rebase``, ``merge``, ``cherry-pick`` or ``revert`` if one is in progress, else None."""
    args: list[str] = ["rev-parse"]
    for name, _ in _OPERATION_PATHS:
        args += ["--git-path", name]
    paths = run_git(args, repo).check().stdout.splitlines()
    for (_, operation), path in zip(_OPERATION_PATHS, paths, strict=True):
        if (repo / path).exists():
            return operation
    return None


def ensure_no_operation_in_progress(repo: Path) -> None:
    """Raise OperationInProgressError naming a rebase, merge, cherry-pick or revert."""
    operation = operation_in_progress(repo)
    if operation is not None:
        raise OperationInProgressError(
            f"repo {repo}: a {operation} is in progress; finish or abort it first"
        )


def has_plan(repo: Path, commit: str) -> bool:
    """Whether ``commit`` has a ``.spoolhq/`` folder: one read-only git call."""
    found = run_git(["ls-tree", "--full-tree", "-d", commit, PLAN_DIR], repo)
    return bool(found.check().stdout)


def uses_sparse_checkout(repo: Path) -> bool:
    """Whether the repository's own config does: SpoolHQ doesn't mix its patterns in then."""
    found = run_git(["config", "--type=bool", "--get", "core.sparseCheckout"], repo)
    return found.stdout.strip() == "true"


def ticket_branch(repo: Path, ticket_id: str, base: str) -> tuple[str, int, int] | None:
    """The ticket's local ``feat/<ticket_id>-…`` branch (the newest if several), its
    commits ahead of ``base`` and the lines they add and remove; None without one."""
    refs = (
        run_git(
            [
                "for-each-ref",
                "--sort=-committerdate",
                "--format=%(refname:short)",
                f"refs/heads/{BRANCH_PREFIX}{ticket_id}-*",
            ],
            repo,
        )
        .check()
        .stdout.split()
    )
    if not refs:
        return None
    count = run_git(["rev-list", "--count", f"{base}..{refs[0]}"], repo).check().stdout
    numstat = run_git(["diff", "--numstat", "-z", f"{base}...{refs[0]}"], repo).check().stdout
    lines = sum(change.added + change.removed for change in parse_numstat(numstat))
    return refs[0], int(count.strip()), lines
