"""Request and response models of the endpoints that delete a project."""

from pydantic import BaseModel, ConfigDict, Field

from spoolhq.services.deletion import Deleted, DeletionReport


class DeletionView(BaseModel):
    """What deleting the project would remove."""

    name: str
    workspace: str
    repo: str | None
    """The repository's folder; null when ``project.yaml`` doesn't say."""
    tickets: int
    worktrees: int
    """Tickets with a worktree: work that isn't merged, and goes too."""
    kept: int
    """Cancelled or discarded runs kept in the repository; they go too."""
    repo_problem: str | None
    """Why the repository can't be deleted; null when it may be."""
    uncommitted: int | None
    """Uncommitted and untracked files (a new folder counts once); null if unknown."""
    has_remote: bool
    unpushed: int | None
    """Commits no remote is known to have; null without a remote or if unknown."""

    @classmethod
    def of(cls, report: DeletionReport) -> "DeletionView":
        return cls.model_validate(
            {
                **vars(report),
                "workspace": str(report.workspace),
                "repo": None if report.repo is None else str(report.repo),
            }
        )


class DeleteProject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delete_repo: bool = False
    """Delete the repository's folder too."""
    confirm_name: str | None = Field(default=None, max_length=64)
    """The project's name, exactly; needed with ``delete_repo``."""


class ProjectDeleted(BaseModel):
    deleted: list[str]
    """Each path that is gone, and ``branch <name>`` per SpoolHQ branch in the repository."""
    left: list[str]
    """What couldn't be deleted and is still there; empty when everything went."""

    @classmethod
    def of(cls, outcome: Deleted) -> "ProjectDeleted":
        return cls(deleted=outcome.deleted, left=outcome.left)
