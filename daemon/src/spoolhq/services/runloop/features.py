"""What stands in the way of planning, editing and discarding a feature. Each reason is the
message of the code that refuses the action, with the work that goes on in the daemon."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from spoolhq.services.planner import (
    Drafts,
    FeatureDetail,
    check_discardable,
    check_editable,
    discard_feature,
    edit_feature,
    feature_detail,
)
from spoolhq.services.projects import ProjectError
from spoolhq.services.runloop.model import RunLoopError
from spoolhq.services.runloop.plan_checks import check_plan
from spoolhq.services.runloop.planning import CANCEL_FIRST, PlanJobs
from spoolhq.services.scheduler import SchedulerError
from spoolhq.services.tickets import Brief, TicketError


@dataclass(frozen=True)
class FeatureStatus:
    """A feature, and why each action isn't possible; None when it is."""

    detail: FeatureDetail
    plan_blocked: str | None
    edit_blocked: str | None
    discard_blocked: str | None


def _reason(*checks: Callable[[], object]) -> str | None:
    try:
        for check in checks:
            check()
    except (RunLoopError, ProjectError, SchedulerError, TicketError) as exc:
        return str(exc)
    return None


def _discard_work(plans: PlanJobs, project: str) -> None:
    plans.refuse_held(project)
    if plans.planning(project):
        raise RunLoopError(CANCEL_FIRST)


def feature_status(
    project: str, feature_id: str, *, projects_dir: Path, home: Path, plans: PlanJobs | None = None
) -> FeatureStatus:
    """TicketError for an unknown feature. ``plans`` are the daemon's; the CLI has none."""

    def plan() -> None:
        if plans is not None:
            plans.check_start(project, feature_id)
        else:
            check_plan(project, feature_id, projects_dir=projects_dir, home=home)

    def held() -> None:
        if plans is not None:
            plans.refuse_held(project)

    def work() -> None:
        if plans is not None:
            _discard_work(plans, project)

    return FeatureStatus(
        detail=feature_detail(project, feature_id, projects_dir=projects_dir),
        plan_blocked=_reason(plan),
        edit_blocked=_reason(
            lambda: check_editable(project, feature_id, projects_dir=projects_dir), held
        ),
        discard_blocked=_reason(
            lambda: check_discardable(project, feature_id, projects_dir=projects_dir), work
        ),
    )


def edit_in_daemon(
    plans: PlanJobs, project: str, feature_id: str, title: str, text: str, if_match: str
) -> Brief:
    """``edit_feature``, refused while the plan is being moved or the project deleted."""
    return edit_feature(
        project,
        feature_id,
        text,
        title=title,
        if_match=if_match,
        projects_dir=plans.projects_dir,
        check=lambda: plans.refuse_held(project),
    )


def discard_in_daemon(plans: PlanJobs, project: str, feature_id: str, edited: list[str]) -> Drafts:
    """``discard_feature``, refused as above and while the planner runs. A planner that starts
    right after looks for the brief again before it writes."""
    return discard_feature(
        project,
        feature_id,
        edited,
        projects_dir=plans.projects_dir,
        check=lambda: _discard_work(plans, project),
    )
