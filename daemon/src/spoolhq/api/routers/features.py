"""Briefs of features and bugs: list, add, read, edit and discard them, and plan one (token
required). Thin: the work is ``services.planner``'s and ``services.runloop``'s."""

from fastapi import APIRouter, Request, Response, Security, status

from spoolhq.api.errors import ApiError, edit_conflict, service_errors
from spoolhq.api.params import (
    FeatureId,
    IfMatch,
    ProjectName,
    require_if_match,
    settings,
    workspace,
)
from spoolhq.api.schemas.features import (
    DiscardFeature,
    FeatureDetailView,
    FeatureDiscarded,
    FeatureInput,
    FeatureList,
)
from spoolhq.api.schemas.plan import PlanStarted
from spoolhq.api.schemas.runs import RunView
from spoolhq.api.security import bearer_scheme
from spoolhq.core.ids import brief_kind
from spoolhq.services.planner import add_feature, list_features
from spoolhq.services.projects import EditConflict
from spoolhq.services.runloop import (
    PlanJobs,
    discard_in_daemon,
    edit_in_daemon,
    feature_status,
)

router = APIRouter(prefix="/api/projects/{name}/features", dependencies=[Security(bearer_scheme)])


def _plans(request: Request) -> PlanJobs:
    plans: PlanJobs = request.app.state.plans
    return plans


def _view(name: str, feature_id: str, request: Request, response: Response) -> FeatureDetailView:
    plans = _plans(request)
    found = feature_status(
        name, feature_id, projects_dir=plans.projects_dir, home=plans.home, plans=plans
    )
    if found.detail.brief is not None:
        response.headers["ETag"] = found.detail.brief.etag
    return FeatureDetailView.of(found)


@router.get("")
def get_features(name: ProjectName, request: Request) -> FeatureList:
    workspace(request, name)
    with service_errors():
        return FeatureList.of(list_features(name, projects_dir=settings(request).projects_dir))


@router.post("", status_code=status.HTTP_201_CREATED)
def post_feature(
    name: ProjectName, body: FeatureInput, request: Request, response: Response
) -> FeatureDetailView:
    """Write a brief as a draft on this machine; 422 with everything that is wrong with it."""
    workspace(request, name)
    with service_errors():
        projects_dir = settings(request).projects_dir
        brief = add_feature(
            name, body.title, body.brief_text(), kind=body.kind, projects_dir=projects_dir
        )
        return _view(name, brief.id, request, response)


@router.get("/{feature_id}")
def get_feature(
    name: ProjectName, feature_id: FeatureId, request: Request, response: Response
) -> FeatureDetailView:
    """The feature, its brief's ETag in the header, and why an action isn't possible now."""
    workspace(request, name)
    with service_errors():
        return _view(name, feature_id, request, response)


@router.put("/{feature_id}")
def put_feature(
    name: ProjectName,
    feature_id: FeatureId,
    body: FeatureInput,
    request: Request,
    response: Response,
    if_match: IfMatch = None,
) -> FeatureDetailView:
    """Change a draft; 409 with the reason when it can't be, 412 with the present one when it
    changed since."""
    workspace(request, name)
    expected = require_if_match(if_match)
    if body.kind != (kind := brief_kind(feature_id)):
        raise ApiError(422, "validation_error", f"{feature_id} is a {kind}, and stays one")
    with service_errors():
        try:
            edit_in_daemon(
                _plans(request), name, feature_id, body.title, body.brief_text(), expected
            )
        except EditConflict as exc:
            present = _view(name, feature_id, request, response)
            raise edit_conflict(exc, present) from exc
        return _view(name, feature_id, request, response)


@router.post("/{feature_id}/plan", status_code=status.HTTP_202_ACCEPTED)
def plan_feature(name: ProjectName, feature_id: FeatureId, request: Request) -> PlanStarted:
    """Draft tickets for this feature alone, like ``plan/generate`` for the whole product."""
    workspace(request, name)
    with service_errors():
        run = _plans(request).start(name, feature=feature_id)
    return PlanStarted(run_id=run.id, run=RunView.of(run))


@router.post("/{feature_id}/discard")
def discard_feature(
    name: ProjectName, feature_id: FeatureId, body: DiscardFeature, request: Request
) -> FeatureDiscarded:
    """Remove its draft brief and all its draft tickets; 409, with nothing changed, when it
    can't be or when ``edited`` aren't the present ones."""
    workspace(request, name)
    with service_errors():
        gone = discard_in_daemon(_plans(request), name, feature_id, body.edited)
    return FeatureDiscarded(tickets=list(gone.tickets), edited=list(gone.edited))
