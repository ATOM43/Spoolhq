"""``POST /api/repos/inspect``: what a folder is, and what a repo in it already has (token
required). Thin: the work is ``services.creation.look_at``'s; it reads files and never runs
a command."""

from dataclasses import asdict

from fastapi import APIRouter, Request, Security

from spoolhq.api.errors import ApiError
from spoolhq.api.params import settings
from spoolhq.api.schemas.repos import FolderView, InspectRepo
from spoolhq.api.security import bearer_scheme
from spoolhq.core.config import home_dir
from spoolhq.services.creation import CreationError, look_at

router = APIRouter(prefix="/api/repos", dependencies=[Security(bearer_scheme)])


@router.post("/inspect")
def inspect(body: InspectRepo, request: Request) -> FolderView:
    """The folder's ``kind`` decides the next step. 422 with field ``path`` for a path a
    creation would refuse; a dirty repo is reported, not refused."""
    config = settings(request)
    own = [config.projects_dir, config.worktrees_dir, home_dir()]
    try:
        found = look_at(body.path, projects_dir=config.projects_dir, own_folders=own)
    except CreationError as exc:
        raise ApiError(422, "validation_error", exc.message, field="path") from exc
    return FolderView.model_validate(asdict(found))
