"""One feature or bug of a project: its brief, its state and its drafts, and whether it can be
planned. ``generate_plan`` plans it, ``approve_plan`` approves it, ``discard_feature`` removes
it. See ``docs/planner.md``."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from spoolhq.core.ids import BriefKind, brief_kind
from spoolhq.services.planner.model import PlannerError
from spoolhq.services.planner.store import recorded_feature
from spoolhq.services.projects import (
    EditConflict,
    Plan,
    Project,
    ProjectError,
    context_state,
    has_code,
    load_project,
    plan_in,
    spec_text,
)
from spoolhq.services.projects.yaml_io import write_atomic
from spoolhq.services.scheduler import PlanProblem, ticket_files_lock
from spoolhq.services.stack import setup_refusal
from spoolhq.services.tickets import (
    Brief,
    BriefListing,
    FeatureState,
    InvalidTicket,
    Ticket,
    TicketError,
    brief_id,
    briefs_of,
    feature_state,
    find_brief,
    list_tickets,
    new_brief,
    next_brief_id,
    path_kind,
    project_run_data,
)

APPROVED: dict[BriefKind, str] = {
    "feature": "{} is approved. Describe the change as a new feature",
    "bug": "{} is approved. Report it again as a new bug",
}
GONE = "The brief of {} is gone"
CHANGED = "{} changed since its plan was made. Plan it again"
DESCRIBE_FIRST = "Describe the project first: one sentence in CONTEXT.md is enough"
CONFIRM_FIRST = "Confirm CONTEXT.md first"
PLAN_FIRST = "Generate the first plan from CONTEXT.md"


@dataclass(frozen=True)
class Feature:
    brief: Brief
    state: FeatureState
    tickets: tuple[str, ...]

    @property
    def approved(self) -> bool:
        return self.brief.committed or self.state != "draft"


@dataclass(frozen=True)
class GoneBrief:
    """A feature that only its draft tickets still name."""

    id: str
    state: FeatureState
    tickets: tuple[str, ...]

    @property
    def error(self) -> str:
        return GONE.format(self.id)


@dataclass(frozen=True)
class FeatureListing:
    features: list[Feature]
    invalid: list[InvalidTicket]
    """The briefs that can't be read."""
    gone: list[GoneBrief]

    def of_kind(self, kind: BriefKind) -> "FeatureListing":
        """Those in the folder of ``kind``, and the gone ones with an id of it."""
        return FeatureListing(
            [feature for feature in self.features if feature.brief.kind == kind],
            [file for file in self.invalid if path_kind(file.file_name) == kind],
            [feature for feature in self.gone if brief_kind(feature.id) == kind],
        )


def _feature(brief: Brief, tickets: Sequence[Ticket]) -> Feature:
    own = [ticket for ticket in tickets if ticket.meta.feature == brief.id]
    return Feature(brief, feature_state(brief.id, own), tuple(ticket.id for ticket in own))


def _gone(found: BriefListing, tickets: Sequence[Ticket]) -> list[GoneBrief]:
    """The briefs that draft ``tickets`` name and that have no file, features first."""
    there = {brief.id for brief in found.briefs}
    there |= {known for file in found.invalid if (known := brief_id(file.file_name))}
    named = {t.meta.feature for t in tickets if t.meta.status == "draft" and t.meta.feature}
    return [
        GoneBrief(i, feature_state(i, tickets), tuple(t.id for t in tickets if t.meta.feature == i))
        for i in sorted(named - there, key=lambda i: (brief_kind(i) == "bug", int(i[1:])))
    ]


def _find(plan: Plan, feature_id: str, tickets: Sequence[Ticket]) -> Brief:
    """``find_brief``, which also says when the file is gone."""
    gone = _gone(briefs_of(plan), tickets)
    if error := next((feature.error for feature in gone if feature.id == feature_id), None):
        raise TicketError(error)
    return find_brief(plan, feature_id)


def list_features(project: str, *, projects_dir: Path) -> FeatureListing:
    """Every feature, by number, then every bug. Raises TicketError when the plan can't be read."""
    run_data = project_run_data(project, projects_dir=projects_dir)
    found = briefs_of(plan_in(run_data))
    tickets = list_tickets(project, projects_dir=projects_dir).tickets
    return FeatureListing(
        [_feature(brief, tickets) for brief in found.briefs], found.invalid, _gone(found, tickets)
    )


def get_feature(project: str, feature_id: str, *, projects_dir: Path) -> Feature:
    """Raises TicketError for an unknown feature and for a brief that can't be read or is gone."""
    run_data = project_run_data(project, projects_dir=projects_dir)
    tickets = list_tickets(project, projects_dir=projects_dir).tickets
    return _feature(_find(plan_in(run_data), feature_id, tickets), tickets)


def _write(run_data: Path, brief: Brief) -> None:
    path = run_data / brief.path
    path.parent.mkdir(exist_ok=True)
    write_atomic(path, brief.source.decode("utf-8"))


def add_feature(
    project: str,
    title: str,
    text: str,
    *,
    kind: BriefKind = "feature",
    projects_dir: Path,
    today: date | None = None,
) -> Brief:
    """Write a new brief as a draft on this machine; a bug's ``text`` is a ``Report``'s.
    TicketValidationError names what is wrong with the title or the text."""
    run_data = project_run_data(project, projects_dir=projects_dir)
    with ticket_files_lock(run_data):
        tickets = list_tickets(project, projects_dir=projects_dir).tickets
        feature_id = next_brief_id(plan_in(run_data), tickets, kind)
        brief = new_brief(feature_id, title, text, today or date.today())
        _write(run_data, brief)
    return brief


def check_editable(project: str, feature_id: str, *, projects_dir: Path) -> Feature:
    """The feature; TicketError with the reason when its brief can't be changed."""
    feature = get_feature(project, feature_id, projects_dir=projects_dir)
    if feature.approved:
        raise TicketError(APPROVED[feature.brief.kind].format(feature_id))
    return feature


def edit_feature(
    project: str,
    feature_id: str,
    text: str | None = None,
    *,
    title: str | None = None,
    if_match: str | None = None,
    projects_dir: Path,
    check: Callable[[], object] = lambda: None,
) -> Brief:
    """Change a draft's title, its text or both; TicketError once it is approved, EditConflict
    when ``if_match`` is given and isn't its ETag. ``check`` raises while other work forbids it;
    it is called under the lock."""
    run_data = project_run_data(project, projects_dir=projects_dir)
    with ticket_files_lock(run_data):
        old = check_editable(project, feature_id, projects_dir=projects_dir).brief
        check()
        if if_match is not None and if_match.strip() != old.etag:
            raise EditConflict(old.etag, old.source)
        title = old.title if title is None else title
        text = old.text if text is None else text
        brief = new_brief(old.id, title, text, old.created, old.file_name)
        _write(run_data, brief)
    return brief


def brief_problems(tickets: Sequence[Ticket], run_data: Path) -> list[PlanProblem]:
    """One for each feature of the draft ``tickets`` whose brief isn't as it was planned."""
    plan, planned = plan_in(run_data), recorded_feature(run_data)
    drafts = [t for t in tickets if t.meta.status == "draft" and t.meta.feature]
    problems = []
    for feature_id in sorted({t.meta.feature for t in drafts if t.meta.feature}):
        try:
            brief = _find(plan, feature_id, drafts)
            message = CHANGED.format(feature_id)
            if planned == (brief.id, brief.digest):
                continue
        except TicketError as exc:
            message = str(exc)
        ids = tuple(t.id for t in drafts if t.meta.feature == feature_id)
        problems.append(PlanProblem("feature_changed", ids, message))
    return problems


# Planning ---------------------------------------------------------------------------------


def is_first_plan(settings: Project, tickets: Sequence[Ticket], described: bool) -> bool:
    """Whether the next plan is the one of the whole product: nothing is approved yet, and all
    code there is came from a template. ``described``: ``CONTEXT.md`` was drafted from the
    code."""
    approved = any(ticket.meta.status != "draft" for ticket in tickets)
    return (
        not approved and not described and (settings.template is not None or not has_code(settings))
    )


@dataclass(frozen=True)
class FeatureTask:
    """What a plan for one feature or bug is made from."""

    brief: Brief
    product: str | None
    """``CONTEXT.md``: background, never a task. None for a bug without a confirmed one."""


def feature_task(project: str, feature_id: str, *, projects_dir: Path) -> FeatureTask:
    """The feature to plan. Raises PlannerError with the reason when it can't be planned now;
    ``load_existing`` refuses it while another plan waits."""
    try:
        feature = get_feature(project, feature_id, projects_dir=projects_dir)
        tickets = list_tickets(project, projects_dir=projects_dir).tickets
        state = context_state(project, projects_dir=projects_dir)
        settings = load_project(project, projects_dir=projects_dir)
        code = has_code(settings)
    except (TicketError, ProjectError) as exc:
        raise PlannerError(str(exc)) from exc
    if feature.state != "draft":
        raise PlannerError(APPROVED[feature.brief.kind].format(feature_id))
    product = spec_text(project, projects_dir=projects_dir) if state == "confirmed" else None
    if feature.brief.kind == "feature":
        if state == "unconfirmed":
            raise PlannerError(CONFIRM_FIRST)
        if product is None:
            raise PlannerError(DESCRIBE_FIRST)
    if not code and (settings.commands.test is None or not tickets):
        raise PlannerError(PLAN_FIRST)
    if settings.commands.test is None and (refused := setup_refusal(settings)):
        raise PlannerError(refused)
    return FeatureTask(feature.brief, product)
