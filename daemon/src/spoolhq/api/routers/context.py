"""``CONTEXT.md`` of an existing project: its state, drafting it from the code, and the user's
confirmation (token required). Thin: the work is ``services.runloop.DescribeJobs``' and
``services.projects.confirm_context``'s."""

from fastapi import APIRouter, Request, Security, status

from spoolhq.api.errors import ApiError, edit_conflict, service_errors
from spoolhq.api.params import ProjectName, settings, workspace
from spoolhq.api.schemas.context import (
    ConfirmContext,
    ContextView,
    DescribeJobView,
    StartDescription,
)
from spoolhq.api.schemas.projects import SpecFile
from spoolhq.api.security import bearer_scheme
from spoolhq.services.projects import (
    EditConflict,
    confirm_context,
    context_status,
    etag_of,
    plan_in,
    text_now,
    write_if_match,
)
from spoolhq.services.runloop import DescribeJobs

router = APIRouter(prefix="/api/projects/{name}/context", dependencies=[Security(bearer_scheme)])


def _jobs(request: Request) -> DescribeJobs:
    jobs: DescribeJobs = request.app.state.descriptions
    return jobs


@router.get("")
def get_context(name: ProjectName, request: Request) -> ContextView:
    """The state of ``CONTEXT.md``, and the job that drafts it."""
    folder = workspace(request, name)
    job = _jobs(request).latest(name)  # first: a job that ended has written its text by now
    with service_errors():
        found = context_status(name, projects_dir=settings(request).projects_dir)
        return ContextView.of(found, etag_of(text_now(plan_in(folder))), job)


@router.post("/draft", status_code=status.HTTP_202_ACCEPTED)
def start_description(
    name: ProjectName, body: StartDescription, request: Request
) -> DescribeJobView:
    """Start drafting ``CONTEXT.md`` from the code, read-only; 409 with the reason when that
    isn't offered, something else works on the project, or the planner's agent isn't ready."""
    with service_errors():
        return DescribeJobView.of(_jobs(request).start(name, replace=body.replace))


@router.post("/draft/cancel")
def cancel_description(name: ProjectName, request: Request) -> DescribeJobView:
    """Stop the job; answers once it ended (at most 15 s)."""
    with service_errors():
        return DescribeJobView.of(_jobs(request).cancel(name))


@router.post("/confirm")
def confirm_text(name: ProjectName, body: ConfirmContext, request: Request) -> ContextView:
    """Confirm the text with this ETag. With the plan in the repository that commits
    ``CONTEXT.md``, and pushes it when there is a remote; 409 with nothing marked when that
    fails, 412 when the text is another one by now."""
    folder = workspace(request, name)
    if _jobs(request).describing(name):
        raise ApiError(409, "conflict", "CONTEXT.md is being drafted. Wait until that is finished")
    with service_errors():
        try:
            write_if_match(
                folder,
                lambda: text_now(plan_in(folder)),
                body.etag,
                lambda: confirm_context(name, projects_dir=settings(request).projects_dir),
            )
        except EditConflict as exc:
            current = SpecFile(content=exc.data.decode("utf-8", errors="replace"))
            raise edit_conflict(exc, current) from exc
    return get_context(name, request)
