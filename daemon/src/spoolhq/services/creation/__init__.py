"""Project creation: a job that makes a project from a template, an existing repo or an
empty repo, or opens one that has a plan, step by step, and rolls back only what it
created. ``check_request`` refuses an unsafe path or template before any job starts;
``CommandChecks`` checks a project's stack commands later;
``look_at`` says what a folder is and ``inspect_repo`` what an existing repo already has.
This package may import ``services.projects``, ``services.templates``, ``services.gates``,
``services.git``, ``services.moving``, ``services.runs``, ``services.tickets`` and (for its
settings list) ``services.agents``.
See ``docs/api.md``.
"""

from spoolhq.services.creation.checks import Check, CheckRefused, CommandChecks
from spoolhq.services.creation.folder import Folder, look_at
from spoolhq.services.creation.inspect import DetectedCommands, RepoInspection, inspect_repo
from spoolhq.services.creation.job import (
    EMPTY_COMMIT_MESSAGE,
    STEPS,
    Job,
    Rollback,
    Runner,
    Step,
    roll_back,
)
from spoolhq.services.creation.jobs import CreationJobs, UnknownJobError
from spoolhq.services.creation.request import (
    MERGE_PRESETS,
    NAME_RULE,
    Checked,
    CreateProject,
    CreationError,
    Local,
    StackCommands,
    check_request,
)

__all__ = [
    "EMPTY_COMMIT_MESSAGE",
    "MERGE_PRESETS",
    "NAME_RULE",
    "STEPS",
    "Check",
    "CheckRefused",
    "Checked",
    "CommandChecks",
    "CreateProject",
    "CreationError",
    "CreationJobs",
    "DetectedCommands",
    "Folder",
    "RepoInspection",
    "Job",
    "Local",
    "Rollback",
    "Runner",
    "StackCommands",
    "Step",
    "UnknownJobError",
    "check_request",
    "inspect_repo",
    "look_at",
    "roll_back",
]
