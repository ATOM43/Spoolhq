"""What refuses a plan before an agent starts, for the daemon and for ``spool feature show``."""

from pathlib import Path

from spoolhq.core.ids import brief_kind
from spoolhq.services.agents import AgentRunner
from spoolhq.services.endpoints.resolve import role_problem
from spoolhq.services.planner import (
    PlannerError,
    design_policy,
    feature_task,
    load_existing,
    present_ui,
    read_spec,
)
from spoolhq.services.projects import Project, check_plannable, run_data_dir, settings_to_run
from spoolhq.services.runloop.model import NotFoundError, RunLoopError, user_errors
from spoolhq.services.stack import check_choosable


def check_plan(
    project: str,
    feature: str | None,
    *,
    projects_dir: Path,
    home: Path,
    runner: AgentRunner | None = None,
) -> tuple[Project, AgentRunner]:
    """The settings and the planner for a plan of the whole product, or of ``feature``, in the
    order in which the CLI refuses; RunLoopError with the reason when there can be none now.
    Without ``runner`` the project's own backend is asked last, since that starts its program."""
    with user_errors():
        settings = settings_to_run(project, projects_dir=projects_dir)
        if feature is None:
            check_plannable(project, projects_dir=projects_dir)
        if feature is None and settings.commands.test is None:
            check_choosable(settings, projects_dir=projects_dir)
    try:
        if feature is None:
            read_spec(run_data_dir(project, projects_dir))
        else:
            feature_task(project, feature, projects_dir=projects_dir)
        load_existing(project, projects_dir=projects_dir, feature=feature)
        bug = feature is not None and brief_kind(feature) == "bug"
        if bug:  # its planner gets its images, whatever the UI spec's setting
            design_policy(settings, home, feature=feature)
        elif settings.context.ui_spec:
            present = present_ui(settings) if feature is not None else None
            design_policy(settings, home, present.images if present else (), feature)
    except PlannerError as exc:
        # As in api/errors.py: "no feature …" and "no bug …" are how the
        # services say that it is unknown.
        unknown = str(exc).startswith(("no feature ", "no bug "))
        raise (NotFoundError if unknown else RunLoopError)(str(exc)) from exc
    if runner is None and (problem := role_problem(settings.agents, "planner", home)):
        raise RunLoopError(problem)
    return settings, runner or settings.agents.runner_for("planner")
