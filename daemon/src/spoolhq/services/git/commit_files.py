"""Reading a commit's files without checking it out."""

from collections.abc import Collection
from pathlib import Path

from spoolhq.services.git.runner import run_git


class CommitFiles:
    """The names and the text files in ``commit`` of ``repo``. A git failure is a
    GitError, never "no such file"."""

    def __init__(self, repo: Path, commit: str) -> None:
        self.repo, self.commit = repo, commit

    def _tree(self, *paths: str) -> dict[str, str]:
        """Path → mode of each entry git lists for ``paths``."""
        args = ("ls-tree", "--full-tree", "-z", self.commit, *paths)
        entries = run_git(args, self.repo).check().stdout.split("\0")
        split = [entry.partition("\t") for entry in entries if entry]
        return {path: info.split(" ", 1)[0] for info, _, path in split}

    def names(self, folder: str) -> Collection[str]:
        """The names in ``folder`` (``""``: the root); empty when it isn't a folder."""
        prefix = f"{folder}/" if folder else ""
        listed = self._tree(prefix) if prefix else self._tree()
        return [path.removeprefix(prefix) for path in listed if path.startswith(prefix)]

    def files(self) -> frozenset[str]:
        """Every file in the commit, repo-relative."""
        args = ("ls-tree", "-r", "--full-tree", "--name-only", "-z", self.commit)
        return frozenset(filter(None, run_git(args, self.repo).check().stdout.split("\0")))

    def read(self, path: str) -> str | None:
        """The file's text; ``None`` when it is missing, a folder or a symlink."""
        if not self._tree(path).get(path, "").startswith("100"):
            return None
        return run_git(("show", f"{self.commit}:{path}"), self.repo).check().stdout
