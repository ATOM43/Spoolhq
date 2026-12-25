"""The screens of the UI spec that a ticket may name in its ``screens`` (token required)."""

from fastapi import APIRouter, Request, Security

from spoolhq.api.errors import service_errors
from spoolhq.api.params import ProjectName, settings, workspace
from spoolhq.api.schemas.ui_screens import UiScreensView
from spoolhq.api.security import bearer_scheme
from spoolhq.services.planner import ui_screens

router = APIRouter(prefix="/api/projects/{name}/ui-screens", dependencies=[Security(bearer_scheme)])


@router.get("")
def get_ui_screens(name: ProjectName, request: Request) -> UiScreensView:
    workspace(request, name)
    with service_errors():
        return UiScreensView.of(ui_screens(name, projects_dir=settings(request).projects_dir))
