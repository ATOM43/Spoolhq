"""The files the planner reads: the repository, or, while a chosen template waits for approval,
a private copy of the project as approval will leave it.

The copy is in the user's cache folder: Codex refuses shared temp folders, and agents can't
read the SpoolHQ home. Each one holds an OS lock while it is used, so a folder that nobody
locks was left by a killed process.
"""

import logging
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from spoolhq.core.config import user_cache_dir
from spoolhq.core.daemon_lock import DaemonLock, LockHeld, acquire_lock
from spoolhq.services.git import GitError, delete_tree, run_git
from spoolhq.services.projects import Project
from spoolhq.services.stack.apply import (
    REFUSALS,
    add_file,
    cannot_apply,
    is_link,
    template_changes,
)
from spoolhq.services.stack.choice import PlannedStack, tracked_files

logger = logging.getLogger(__name__)

PREFIX = "view-"
LOCK = "lock"


@dataclass(frozen=True)
class PlannerFiles:
    folder: Path
    """The planner's working directory."""
    names: list[str] | None
    """Every file it can plan with, relative to ``folder``; None when git can't list them."""


def _delete_leftovers(root: Path) -> None:
    """Delete the views that no running process holds, and nothing else in ``root``."""
    try:
        folders = [p for p in root.iterdir() if p.name.startswith(PREFIX)]
        for folder in folders:
            if is_link(folder) or not folder.is_dir():
                continue
            try:
                acquire_lock(folder / LOCK).release()  # Windows deletes no open file
            except LockHeld:
                continue
            delete_tree(folder)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("couldn't look for old planner folders", extra={"error": str(exc)})


def _new_folder(root: Path) -> tuple[Path, DaemonLock]:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    while True:
        folder = Path(tempfile.mkdtemp(prefix=PREFIX, dir=root))  # mode 0700
        try:
            return folder, acquire_lock(folder / LOCK)
        except LockHeld:  # another process took it for a leftover just now
            continue


def _drop_outside_links(view: Path) -> None:
    root = Path(os.path.realpath(view))
    paths = [Path(at, name) for at, dirs, files in os.walk(view) for name in [*dirs, *files]]
    links = [path for path in paths if is_link(path)]
    for path in [p for p in links if not Path(os.path.realpath(p)).is_relative_to(root)]:
        path.unlink()


def _build(stack: PlannedStack, view: Path, index: Path) -> list[str]:
    """Fill ``view``; ``index`` is a throwaway git index, so the user's stays as it is."""
    repo, branch = stack.settings.repo_path, stack.settings.default_branch
    with template_changes(stack) as (new, ignores):
        view.mkdir()
        run_git(["read-tree", f"refs/heads/{branch}"], repo, index=index).check()
        run_git(
            ["checkout-index", "--all", f"--prefix={view.as_posix()}/"], repo, index=index
        ).check()
        _drop_outside_links(view)  # before anything is written through one
        for name, source in new.items():
            (view / name).unlink(missing_ok=True)  # committed, but its deletion is staged
            add_file(view, name, source, [])
        for name, data in ignores.items():
            (view / name).write_bytes(data)
    # Codex runs only inside a git repository. No template: that could bring hooks along.
    run_git(["init", "--quiet", "--template=", f"--initial-branch={branch}"], view).check()
    listed = run_git(["ls-files", "--others", "-z"], view).check().stdout
    return [name for name in listed.split("\0") if name]


def added_files(files: PlannerFiles, repo: Path) -> dict[str, int]:
    """What a view has that ``repo`` doesn't, with each file's size: the template's files.
    Nothing when the planner reads the repository itself."""
    if files.folder == repo or files.names is None:
        return {}
    known = set(tracked_files(repo))
    paths = {name: files.folder / name for name in files.names if name not in known}
    return {n: p.lstat().st_size for n, p in paths.items() if p.is_file() and not is_link(p)}


@contextmanager
def planner_files(settings: Project, stack: PlannedStack | None) -> Iterator[PlannerFiles]:
    """The files for one planner run. With a template in ``stack``, a view that is deleted at
    the end; StackError, as approval would say it, when the template can't go in."""
    root = user_cache_dir() / "spoolhq" / "plan"
    _delete_leftovers(root)
    if stack is None or stack.choice.template is None:
        names: list[str] | None = None
        try:
            names = tracked_files(settings.repo_path)
        except GitError as exc:
            logger.warning("can't list the repository's files", extra={"error": str(exc)})
        yield PlannerFiles(settings.repo_path, names)
        return
    try:
        folder, lock = _new_folder(root)
    except OSError as exc:
        raise cannot_apply(stack, exc) from exc
    try:
        view = folder / settings.name
        try:
            names = _build(stack, view, folder / "index")
        except REFUSALS as exc:
            raise cannot_apply(stack, exc) from exc
        yield PlannerFiles(view, names)
    finally:
        lock.release()
        delete_tree(folder)
