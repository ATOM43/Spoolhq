"""Auditing a project (token required). Thin: the work is ``services.runloop.AuditJobs``'."""

from fastapi import APIRouter, Request, Security, status

from spoolhq.api.errors import service_errors
from spoolhq.api.params import ProjectName, workspace
from spoolhq.api.schemas.audit import AuditJobView, AuditView
from spoolhq.api.security import bearer_scheme
from spoolhq.services.runloop import AuditJobs

router = APIRouter(prefix="/api/projects/{name}/audit", dependencies=[Security(bearer_scheme)])


def _jobs(request: Request) -> AuditJobs:
    jobs: AuditJobs = request.app.state.audits
    return jobs


@router.get("")
def get_audit(name: ProjectName, request: Request) -> AuditView:
    """The job, and the last report with what changed since the one before."""
    run_data = workspace(request, name)
    job = _jobs(request).latest(name)  # first: a job that ended has written its report by now
    return AuditView.of(run_data, job)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def start_audit(name: ProjectName, request: Request) -> AuditJobView:
    """Start measuring the last commit of the default branch in a temporary copy; 409 with the
    reason while something else works on the project."""
    workspace(request, name)
    with service_errors():
        return AuditJobView.of(_jobs(request).start(name))


@router.post("/cancel")
def cancel_audit(name: ProjectName, request: Request) -> AuditJobView:
    """Stop the job; answers once its copy is removed (at most 15 s)."""
    with service_errors():
        return AuditJobView.of(_jobs(request).cancel(name))
