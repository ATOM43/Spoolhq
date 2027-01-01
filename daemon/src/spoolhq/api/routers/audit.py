"""Auditing a project (token required). Thin: the work is ``services.runloop.AuditJobs``'."""

from fastapi import APIRouter, Request, Response, Security, status

from spoolhq.api.errors import edit_conflict, service_errors
from spoolhq.api.params import IfMatch, ProjectName, require_if_match, workspace
from spoolhq.api.schemas.audit import AuditJobView, AuditView, StartAudit
from spoolhq.api.security import bearer_scheme
from spoolhq.services.audit import Choice, choice_data, read_choice, save_choice
from spoolhq.services.projects import EditConflict, etag_of
from spoolhq.services.runloop import AuditJobs

router = APIRouter(prefix="/api/projects/{name}/audit", dependencies=[Security(bearer_scheme)])


def _jobs(request: Request) -> AuditJobs:
    jobs: AuditJobs = request.app.state.audits
    return jobs


@router.get("")
def get_audit(name: ProjectName, request: Request, response: Response) -> AuditView:
    """The job, the last report with what changed since the one before, and what the user
    decided, whose ETag this is."""
    run_data = workspace(request, name)
    response.headers["ETag"] = etag_of(choice_data(run_data))
    job = _jobs(request).latest(name)  # first: a job that ended has written its report by now
    return AuditView.of(run_data, job)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def start_audit(
    name: ProjectName, request: Request, body: StartAudit | None = None
) -> AuditJobView:
    """Start looking at the last commit of the default branch in a temporary copy: code measures,
    then the planner's agent reads; 409 with the reason while something else works on the
    project."""
    body = body or StartAudit()
    workspace(request, name)
    with service_errors():
        return AuditJobView.of(
            _jobs(request).start(name, wish=body.wish, measure_only=body.measure_only)
        )


@router.post("/cancel")
def cancel_audit(name: ProjectName, request: Request) -> AuditJobView:
    """Stop the job; answers once its copy is removed (at most 15 s)."""
    with service_errors():
        return AuditJobView.of(_jobs(request).cancel(name))


@router.put("/choice")
def put_choice(
    name: ProjectName, body: Choice, request: Request, response: Response, if_match: IfMatch = None
) -> Choice:
    """Keep what the user decided: the findings to leave out, by id, and the structure to aim for.
    ``confirmed`` without a ``target`` takes the last report's. 409 for an unknown finding."""
    run_data = workspace(request, name)
    expected = require_if_match(if_match)
    with service_errors():
        try:
            response.headers["ETag"] = save_choice(run_data, body, expected)
        except EditConflict as exc:
            raise edit_conflict(exc, read_choice(run_data)) from exc
        return read_choice(run_data)
