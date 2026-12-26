"""Work that is kept when a ticket's branch is deleted without a merge (T131).

The branch's tip stays as ``refs/spoolhq/kept/<ticket>/<run id>``: no branch, so nothing
shows or pushes it, but git never collects its commits while the ref is there. Which refs
are a project's own is in its run log (``services/runs/kept.py``), since several projects
may use one repository. See ``docs/git.md#kept-work``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.git.repo import branch_sha
from spoolhq.services.git.runner import command_error, run_git
from spoolhq.services.git.worktrees import WorktreeManager

KEPT_PREFIX = "refs/spoolhq/kept/"
_NONE = "0" * 40


@dataclass(frozen=True)
class Kept:
    ref: str
    commit: str
    commits: int
    """How many commits it has that the default branch doesn't."""


def kept_refs(repo: Path) -> dict[str, str]:
    """Every kept ref of the repository, with its commit."""
    listed = run_git(["for-each-ref", "--format=%(refname) %(objectname)", KEPT_PREFIX], repo)
    pairs = (line.split(" ") for line in listed.check().stdout.splitlines())
    return {ref: commit for ref, commit in pairs}


def keep_branch(
    manager: WorktreeManager, ticket_id: str, run_id: int, branch: str | None = None
) -> Kept | None:
    """Keep the tip of the ticket's branch, by default that of its worktree. None when the
    branch has nothing the default branch lacks, or isn't one that ``teardown`` deletes."""
    if branch is None:
        infos = {info.ticket_id: info for info in manager.list_worktrees()}
        branch = infos[ticket_id].branch if ticket_id in infos else None
    if branch is None or branch == manager.default_branch or manager.marker(branch) is None:
        return None
    repo, commit = manager.repo, branch_sha(manager.repo, branch)
    if commit is None:
        return None
    ahead = run_git(["rev-list", "--count", f"refs/heads/{manager.default_branch}..{commit}"], repo)
    commits = int(ahead.check().stdout)
    if commits == 0:
        return None
    # Another project on this repository may have the same ticket and run number.
    taken, number = kept_refs(repo), 1
    base = ref = f"{KEPT_PREFIX}{ticket_id}/{run_id}"
    while taken.get(ref, commit) != commit:
        number += 1
        ref = f"{base}-{number}"
    if ref not in taken:
        run_git(["update-ref", ref, commit, _NONE], repo).check()
    return Kept(ref, commit, commits)


def drop_refs(repo: Path, refs: Mapping[str, str]) -> list[str]:
    """Delete each of the kept ``refs`` that still points to its commit; those that are gone."""
    there, gone = kept_refs(repo), []
    for ref, commit in refs.items():
        if there.get(ref) == commit:
            deleted = run_git(["update-ref", "-d", ref, commit], repo)
            if deleted.returncode != 0:
                raise command_error(deleted)
            gone.append(ref)
    return gone
