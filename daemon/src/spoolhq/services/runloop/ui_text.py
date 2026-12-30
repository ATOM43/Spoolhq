"""The UI spec's text (``<workspace>/UI.md``) as the Spec tab edits it: when it may change,
and saving it. It is saved as it is, also with errors: the UI spec's view and the approval
report them."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from spoolhq.services.planner import UI_SPEC_FILE, generated_at
from spoolhq.services.projects import load_project, read_with_etag, run_data_dir, write_if_match
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.runloop.model import NotFoundError, RunLoopError, user_errors
from spoolhq.services.runloop.planning import PLANNING, PlanJobs
from spoolhq.services.runs import RunStatus
from spoolhq.services.scheduler import SchedulerError
from spoolhq.services.scheduler.create import tickets_lock
from spoolhq.services.tickets import list_tickets

MAX_BYTES = 1024 * 1024
APPROVED = "The UI spec is approved. To change it, generate a new plan"


@dataclass(frozen=True)
class UiText:
    content: str
    etag: str
    read_only: str | None
    """Why it can't be edited now."""


def read_ui_text(plans: PlanJobs, project: str) -> UiText:
    """NotFoundError without a UI spec, and when it is turned off."""
    path = _path(plans, project)
    try:
        data, etag = read_with_etag(path)
    except FileNotFoundError:
        raise NotFoundError(f"'{project}' has no UI spec yet") from None
    except OSError as exc:
        raise RunLoopError(f"cannot read {path}: {exc}") from exc
    reason = _file_problem(data) or (PLANNING if plans.planning(project) else None)
    return UiText(data.decode("utf-8", "replace"), etag, reason or _approved(plans, project))


def save_ui_text(plans: PlanJobs, project: str, content: str, if_match: str) -> str:
    """Save ``content``; the new ETag. EditConflict when the file isn't at ``if_match``,
    RunLoopError when it can't be edited now."""
    path = _path(plans, project)
    if reason := read_ui_text(plans, project).read_only:
        raise RunLoopError(reason)
    try:
        size = len(content.encode("utf-8"))
    except UnicodeEncodeError:
        raise RunLoopError("the text has half a surrogate pair, which no file can hold") from None
    if size > MAX_BYTES:
        raise RunLoopError("the UI spec is over 1 MB")

    def write() -> None:
        # Neither an approval nor a planner may read it while this decides.
        with tickets_lock(path.parent), plans.not_planning(project):
            if reason := _approved(plans, project):
                raise RunLoopError(reason)
            write_atomic(path, content)

    try:
        return write_if_match(path.parent, path, if_match, write)
    except (SchedulerError, OSError) as exc:  # not EditConflict, which the caller answers
        raise RunLoopError(f"cannot save the UI spec: {exc}") from exc


def _path(plans: PlanJobs, project: str) -> Path:
    with user_errors():
        settings = load_project(project, projects_dir=plans.projects_dir)
    if not settings.context.ui_spec:
        raise NotFoundError(f"the UI spec is turned off for '{project}'")
    return run_data_dir(project, plans.projects_dir) / UI_SPEC_FILE


def _file_problem(data: bytes) -> str | None:
    """Why saving the text would lose something of the file."""
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return f"{UI_SPEC_FILE} is not UTF-8 text. Fix it in another editor"
    return f"{UI_SPEC_FILE} is over 1 MB" if len(data) > MAX_BYTES else None


def _approved(plans: PlanJobs, project: str) -> str | None:
    """The reason when no draft waits and the last plan was approved. A plan run that
    failed after that plan was written may be corrected here."""
    with user_errors():
        tickets = list_tickets(project, projects_dir=plans.projects_dir).tickets
    if not tickets or any(ticket.meta.status == "draft" for ticket in tickets):
        return None
    last = plans.latest(project)
    if last is None or last.run.status is RunStatus.DONE:
        return APPROVED
    written = generated_at(run_data_dir(project, plans.projects_dir))
    later = written is None or _time(last.run.started_at) >= _time(written)
    return None if later else APPROVED


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)
