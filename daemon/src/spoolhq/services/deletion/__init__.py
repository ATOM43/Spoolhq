"""Deleting a project: SpoolHQ's own data, and its repository only when asked.

``report`` says what would go and whether the repository may; ``delete`` does it. Neither
knows what runs in the daemon: ``services/runloop/deleting.py`` checks that first, and
``spool project delete`` works only while no daemon runs. See "Deleting a project" in
``docs/api.md``.
"""

from spoolhq.services.deletion.delete import Deleted, delete_leftovers, delete_project
from spoolhq.services.deletion.report import (
    DeletionRefused,
    DeletionReport,
    Folders,
    check_repo,
    report,
)

__all__ = [
    "Deleted",
    "DeletionRefused",
    "DeletionReport",
    "Folders",
    "check_repo",
    "delete_leftovers",
    "delete_project",
    "report",
]
