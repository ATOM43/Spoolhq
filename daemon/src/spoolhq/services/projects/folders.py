"""Where a project's files are on this machine: ``<projects_dir>/<name>/``, its workspace.

Code outside this package never asks for "the project's folder". It asks for the run data
(``run_data_dir``) or for the plan (``plan.open_plan``), because the plan may live somewhere
else. ``scripts/check_plan_access.py`` keeps it so.
"""

import logging
import uuid
from pathlib import Path

from spoolhq.services.projects.errors import FILE_NAME, ProjectError
from spoolhq.services.projects.files import edit_lock
from spoolhq.services.projects.model import SLUG_RE, SLUG_RULE

logger = logging.getLogger(__name__)

CONTEXT_FILE = "CONTEXT.md"
TICKETS_DIR = "tickets"


def project_dir(name: str, projects_dir: Path) -> Path:
    """The workspace folder for ``name``, refusing names that are not slugs. Only for
    creating, listing and deleting projects."""
    if not SLUG_RE.fullmatch(name):
        raise ProjectError(f"invalid project name {name!r}: {SLUG_RULE}")
    return projects_dir / name


def run_data_dir(name: str, projects_dir: Path) -> Path:
    """The folder for what only this machine needs: runs, drafts, logs, locks, own prompts,
    the applied template's description and everything in ``.spoolhq/``."""
    return project_dir(name, projects_dir)


def is_project(name: str, projects_dir: Path) -> bool:
    """Whether ``name`` is a project here: its workspace has a ``project.yaml``."""
    return (project_dir(name, projects_dir) / FILE_NAME).is_file()


def is_name_taken(name: str, projects_dir: Path) -> bool:
    """Whether anything is in the place of a new project's workspace."""
    folder = project_dir(name, projects_dir)
    return folder.exists() or folder.is_symlink()


def list_workspaces(projects_dir: Path) -> list[Path]:
    """Every project workspace in ``projects_dir``, sorted by name.

    A workspace is a folder with a slug name and a ``project.yaml``; staging folders
    left by an interrupted ``init_project`` and stray files are skipped.
    """
    if not projects_dir.is_dir():
        return []
    return sorted(
        (
            path
            for path in projects_dir.iterdir()
            if SLUG_RE.fullmatch(path.name) and path.is_dir() and (path / FILE_NAME).is_file()
        ),
        key=lambda path: path.name,
    )


def hide_workspace(name: str, projects_dir: Path) -> tuple[Path, Path]:
    """Take the workspace out of the list, before it is deleted: where it is now, and where it
    was. Both are the same when it can't be renamed."""
    folder = project_dir(name, projects_dir)
    hidden = projects_dir / f".{name}.{uuid.uuid4().hex[:8]}.deleted"
    with edit_lock(folder):  # no edit is half written
        try:
            folder.rename(hidden)
        except OSError as exc:
            logger.warning(
                "cannot rename the workspace", extra={"project": name, "error": str(exc)}
            )
            return folder, folder
    return hidden, folder
