"""Deleting a project: what would go, and the deletion (token required)."""

from fastapi import APIRouter, Request, Security

from spoolhq.api.errors import ApiError
from spoolhq.api.params import ProjectName, workspace
from spoolhq.api.schemas.deletion import DeleteProject, DeletionView, ProjectDeleted
from spoolhq.api.security import bearer_scheme
from spoolhq.services.deletion import DeletionRefused, report
from spoolhq.services.runloop import ProjectDeletions

router = APIRouter(prefix="/api/projects/{name}", dependencies=[Security(bearer_scheme)])


@router.get("/deletion")
def get_deletion(name: ProjectName, request: Request) -> DeletionView:
    """What deleting the project would remove, and whether its repository may go too."""
    workspace(request, name)
    deletions: ProjectDeletions = request.app.state.deletions
    return DeletionView.of(report(name, deletions.folders))


@router.post("/delete")
def delete_project(name: ProjectName, body: DeleteProject, request: Request) -> ProjectDeleted:
    """Delete the project, and its repository only with ``delete_repo``; 409 with the
    reason, and nothing changed, while something works on it or the repository may not go."""
    workspace(request, name)
    deletions: ProjectDeletions = request.app.state.deletions
    try:
        outcome = deletions.delete(
            name, delete_repo=body.delete_repo, confirm_name=body.confirm_name
        )
    except DeletionRefused as exc:
        raise ApiError(409, "conflict", str(exc), field=exc.field) from exc
    return ProjectDeleted.of(outcome)
