"""The reference images for the design run: list, add, describe and remove (token required).
Every change answers with the new list.

Each route also takes the name as ``?file_name=``, and describing one also answers POST: the
desktop app's bridge passes neither percent-encoded paths nor PATCH.
"""

from pathlib import Path

from fastapi import APIRouter, Request, Security

from spoolhq.api.errors import service_errors
from spoolhq.api.params import ProjectName, settings, workspace
from spoolhq.api.schemas.ui_references import AddUiReference, UiReferences
from spoolhq.api.security import bearer_scheme
from spoolhq.core.config import home_dir
from spoolhq.services.planner import (
    ImageAbout,
    add_ui_image,
    describe_ui_image,
    list_ui_images,
    remove_ui_image,
)
from spoolhq.services.projects import Project, load_project

router = APIRouter(
    prefix="/api/projects/{name}/ui-references", dependencies=[Security(bearer_scheme)]
)


def _project(name: str, request: Request) -> tuple[Project, Path]:
    folder = workspace(request, name)
    return load_project(name, projects_dir=settings(request).projects_dir), folder


def _list(project: Project, folder: Path) -> UiReferences:
    return UiReferences.of(list_ui_images(project, folder, home_dir()), project.context.ui_spec)


@router.get("")
def get_ui_references(name: ProjectName, request: Request) -> UiReferences:
    with service_errors():
        return _list(*_project(name, request))


@router.put("")
@router.put("/{file_name:path}")
def put_ui_reference(
    name: ProjectName, file_name: str, body: AddUiReference, request: Request
) -> UiReferences:
    """Commit an image to the default branch; 409 ``already_exists`` without ``replace``."""
    with service_errors():
        project, folder = _project(name, request)
        about = ImageAbout(**body.model_dump(include={"note", "view"}, exclude_unset=True))
        add_ui_image(project, folder, file_name, body.content, about, replace=body.replace)
        return _list(project, folder)


@router.post("")
@router.patch("/{file_name:path}")
def describe_ui_reference(
    name: ProjectName, file_name: str, body: ImageAbout, request: Request
) -> UiReferences:
    """Set ``note``, ``view`` or both, without a commit; null clears one."""
    with service_errors():
        project, folder = _project(name, request)
        describe_ui_image(project, folder, file_name, body.model_dump(exclude_unset=True))
        return _list(project, folder)


@router.delete("")
@router.delete("/{file_name:path}")
def delete_ui_reference(name: ProjectName, file_name: str, request: Request) -> UiReferences:
    """Remove a committed image with a commit, an uncommitted one from the folder."""
    with service_errors():
        project, folder = _project(name, request)
        remove_ui_image(project, folder, file_name)
        return _list(project, folder)
