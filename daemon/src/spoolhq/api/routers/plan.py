"""Plan endpoints: the plan's state and problems, generate a project's plan from its
spec, cancel that, read and edit its UI spec and approve it (token required). Thin: the work is
``services.runloop.PlanJobs``'s, which runs the planner on the daemon's worker and records
it in the run log as a run of kind ``plan``.
"""

from fastapi import APIRouter, Request, Response, Security, status

from spoolhq.api.errors import edit_conflict, service_errors
from spoolhq.api.params import IfMatch, ProjectName, require_if_match, workspace
from spoolhq.api.schemas.plan import (
    GeneratePlan,
    PlanApproved,
    PlanStarted,
    PlanUiSpec,
    PlanView,
    SaveUiSpecText,
    UiSpecText,
)
from spoolhq.api.schemas.runs import RunView
from spoolhq.api.security import bearer_scheme
from spoolhq.services.projects import EditConflict
from spoolhq.services.runloop import PlanJobs, read_ui_text, save_ui_text

router = APIRouter(prefix="/api/projects/{name}/plan", dependencies=[Security(bearer_scheme)])


def _plans(request: Request) -> PlanJobs:
    plans: PlanJobs = request.app.state.plans
    return plans


@router.get("")
def get_plan(name: ProjectName, request: Request) -> PlanView:
    with service_errors():
        plans = _plans(request)
        return PlanView.of(plans.overview(name), plans.latest(name))


@router.get("/ui-spec")
def get_ui_spec(name: ProjectName, request: Request) -> PlanUiSpec:
    """The project's UI spec (``UI.md``) in parts, or its raw text when it has errors."""
    with service_errors():
        return PlanUiSpec.of(_plans(request).ui_spec(name))


def _ui_text(name: str, request: Request, response: Response) -> UiSpecText:
    text = read_ui_text(_plans(request), name)
    response.headers["ETag"] = text.etag
    return UiSpecText(content=text.content, read_only=text.read_only)


@router.get("/ui-spec/text")
def get_ui_spec_text(name: ProjectName, request: Request, response: Response) -> UiSpecText:
    """``UI.md`` as it is stored, and why it can't be edited now."""
    workspace(request, name)
    with service_errors():
        return _ui_text(name, request, response)


@router.put("/ui-spec/text")
def put_ui_spec_text(
    name: ProjectName,
    body: SaveUiSpecText,
    request: Request,
    response: Response,
    if_match: IfMatch = None,
) -> UiSpecText:
    """Save ``UI.md`` as it is, also with errors; 409 with the reason when it is read-only."""
    workspace(request, name)
    expected = require_if_match(if_match)
    with service_errors():
        try:
            etag = save_ui_text(_plans(request), name, body.content, expected)
        except EditConflict as exc:
            raise edit_conflict(exc, _ui_text(name, request, response)) from exc
    response.headers["ETag"] = etag
    return UiSpecText(content=body.content)


@router.post("/generate", status_code=status.HTTP_202_ACCEPTED)
def generate_plan(
    name: ProjectName, request: Request, body: GeneratePlan | None = None
) -> PlanStarted:
    with service_errors():
        run = _plans(request).start(name, body.template_description if body else None)
    return PlanStarted(run_id=run.id, run=RunView.of(run))


@router.post("/cancel")
def cancel_plan(name: ProjectName, request: Request) -> RunView:
    """Stop the planner; the run ends as ``cancelled`` and no ticket changes."""
    with service_errors():
        return RunView.of(_plans(request).cancel(name))


@router.post("/approve")
def approve_plan(name: ProjectName, request: Request) -> PlanApproved:
    with service_errors():
        return PlanApproved(approved=list(_plans(request).approve(name)))
