"""Reading one folder of a commit byte for byte, with as few git calls as possible."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.git.remote import remote_ref
from spoolhq.services.git.runner import GitError, run_git, run_git_bytes

LINK, SUBMODULE = "120000", "160000"


@dataclass(frozen=True)
class TreeEntry:
    mode: str
    """``LINK``, ``SUBMODULE`` or a file's."""
    sha: str
    size: int
    """0 for a submodule."""


def branch_tips(repo: Path, branch: str) -> tuple[str, str | None]:
    """The commits of the local branch ``branch`` and of the remote's as last fetched, in one
    git call. The name is taken as it is, so ``main~1`` is no branch."""
    refs = [f"refs/heads/{branch}", remote_ref(branch)]
    listed = run_git(["for-each-ref", "--format=%(refname) %(objectname)", *refs], repo)
    tips = dict(line.rsplit(" ", 1) for line in listed.check().stdout.splitlines())
    if refs[0] not in tips:
        raise GitError(f"branch {branch!r} not found in {repo}")
    return tips[refs[0]], tips.get(refs[1])


def tree_entries(repo: Path, commit: str, *paths: str) -> dict[str, TreeEntry]:
    """Everything below the folders ``paths`` of ``commit``, or the path itself when it is no
    folder: path in the repository → entry. Empty when there is nothing."""
    args = ["ls-tree", "-r", "-l", "-z", "--full-tree", commit, *paths]
    found = {}
    for line in run_git(args, repo).check().stdout.split("\0"):
        if line:
            info, _, path = line.partition("\t")
            mode, _kind, sha, size = info.split()
            found[path] = TreeEntry(mode, sha, 0 if size == "-" else int(size))
    return found


def read_blobs(repo: Path, shas: Sequence[str]) -> list[bytes]:
    """The content of each blob, in one git call; no filter or line-ending rule is applied."""
    if not shas:
        return []
    data = run_git_bytes(["cat-file", "--batch"], repo, stdin="\n".join(shas).encode() + b"\n")
    blobs, start = [], 0
    for sha in shas:
        end = data.index(b"\n", start)
        header = data[start:end].decode("ascii", "replace").split()
        if len(header) != 3 or header[1] != "blob":
            raise GitError(f"git cannot read {sha}: {' '.join(header)}")
        start = end + 1 + int(header[2]) + 1  # the content ends with a line break of git's own
        blobs.append(data[end + 1 : start - 1])
    return blobs
