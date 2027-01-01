"""Request and response models of the plan endpoints."""

from pydantic import BaseModel, Field

from spoolhq.api.schemas.runs import RunView
from spoolhq.services.planner import (
    PlanOverview,
    PlanState,
    UiSpecView,
    screen_text,
    without_heading,
)
from spoolhq.services.runloop import PlanRun
from spoolhq.services.scheduler import InputState, PlanProblem
from spoolhq.services.stack import PlannedStack


class GeneratePlan(BaseModel):
    template_description: str | None = Field(default=None, max_length=200_000)
    """The applied stack template's description (untrusted); ``None`` until T16."""


class PlanStarted(BaseModel):
    run_id: int
    run: RunView


class PlanApproved(BaseModel):
    approved: list[str]


class PlanProblemView(BaseModel):
    code: str
    """``cycle``, ``unknown_dependency``, ``duplicate_id``, ``missing_done_when``,
    ``invalid_ticket``, ``invalid_check``, ``stack_changed``, ``setup_ticket``,
    ``unknown_screen``, ``ui_spec_invalid`` or, as warnings only, ``unanchored_criteria``,
    ``undeclared_interface``, ``unvalidated_checks``, ``ui_spec``, ``uncovered_screens``,
    ``ui_shell``, ``ui_spec_edited``, ``small_tickets``, ``unmatched_deletions``,
    ``unrunnable_command``, ``uncovered_part``, ``untested_interface``,
    ``no_data_value``, ``large_ticket`` and ``not_understood``. ``feature_changed`` is a
    problem: the brief isn't as it was planned."""
    message: str
    ticket_ids: list[str]
    """The tickets it is about; a cycle's members in work order."""


def _view(problem: PlanProblem) -> PlanProblemView:
    return PlanProblemView(
        code=problem.code, message=problem.message, ticket_ids=list(problem.ticket_ids)
    )


class PlanRunView(BaseModel):
    """The latest run that drafted the plan, whatever else runs."""

    id: int
    attempt: int | None
    """Its attempt's number, as in the run's event routes; null before it starts."""
    status: str
    reason: str | None
    feature: str | None
    """The feature it planned, like ``F01``; null for the whole product and for older runs."""
    started_at: str
    ended_at: str | None

    @classmethod
    def of(cls, found: PlanRun) -> "PlanRunView":
        run = found.run
        return cls(
            id=run.id,
            attempt=found.attempt,
            status=run.status.value,
            reason=run.reason,
            feature=found.feature,
            started_at=run.started_at,
            ended_at=run.ended_at,
        )


class PlanStackView(BaseModel):
    """What approving the plan applies: a template goes into the repository, or a new stack
    gets its commands and the setup ticket its approved dependencies."""

    template: str | None
    """Null for a new stack and for existing code."""
    existing: bool
    """The code is there, and the setup ticket only adds what lint and the tests need:
    ``dependencies`` are the packages to add, and ``commands`` are as they will be."""
    summary: str | None
    reason: str
    """The agent's, one line (untrusted)."""
    commands: dict[str, str]
    """What ``project.yaml`` gets as ``commands``."""
    languages: list[str]
    """A new stack's: ``python``, ``node``, ``rust``. Empty with a template."""
    dependencies: dict[str, list[str]]
    """A new stack's direct dependencies per language (package names, from the agent)."""
    setup_ticket: str | None
    """The ticket that sets a new stack up, and may use ``dependencies`` without asking."""

    @classmethod
    def of(cls, stack: PlannedStack, setup_ticket: str | None) -> "PlanStackView":
        new = stack.choice.stack
        return cls(
            template=stack.choice.template,
            existing=stack.choice.code is not None,
            summary=stack.summary,
            reason=stack.choice.reason,
            commands=stack.settings.commands.model_dump(exclude_none=True),
            languages=list(new.languages) if new else [],
            dependencies={k: list(v) for k, v in new.dependencies.items()} if new else {},
            setup_ticket=setup_ticket,
        )


class PlanUiCommit(BaseModel):
    """What approving the plan commits to the default branch for the UI."""

    spec: bool
    """Whether a file of the UI spec under ``docs/ui`` changes."""
    images: list[str]
    """The untracked reference images it adds, repo-relative (untrusted names)."""
    folder: str
    """The reference folder the images are in."""


class MissingInput(BaseModel):
    path: str
    """Repo-relative (untrusted)."""
    state: InputState
    """``uncommitted``: only in the user's folder."""
    ticket_ids: list[str]


class NotBuiltPart(BaseModel):
    part: str
    """Its number in the task, like ``S12``."""
    text: str
    """The task's own words, one line (untrusted)."""
    why: str
    """``person`` or ``out_of_scope``."""
    note: str
    """The planner's reason, one line (untrusted)."""


class TaskPart(BaseModel):
    part: str
    """Its number in the task, like ``S12``."""
    text: str
    """Its first words, one line (untrusted)."""


class UnderstoodEntry(BaseModel):
    text: str
    """What the planner understood, one line (untrusted)."""
    kind: str
    """``assumed`` (the task leaves it open and the planner chose) or ``stated``."""
    parts: list[TaskPart]
    """The parts of the task it rests on."""


class PlanView(BaseModel):
    state: PlanState
    generated_at: str | None
    ticket_count: int
    """The drafts while ``state`` is ``draft``, else every ticket."""
    total_h: float
    problems: list[PlanProblemView]
    """What stops approval."""
    warnings: list[PlanProblemView]
    """``unanchored_criteria`` and ``undeclared_interface`` per ticket, one
    ``unvalidated_checks``, ``ui_spec`` and ``uncovered_screens``, and ``ui_shell`` per ticket
    or for the plan, ``ui_spec_edited`` per file, one ``small_tickets``, and
    ``unmatched_deletions``, ``unrunnable_command``, ``untested_interface``,
    ``no_data_value`` and ``large_ticket`` per ticket, ``uncovered_part`` per part of the
    task, and one ``not_understood``: shown, never blocking approval."""
    missing_inputs: list[MissingInput]
    """The files the drafts need and the default branch doesn't have, once per path; read
    again with each request. Approving is possible all the same."""
    not_built: list[NotBuiltPart]
    """The parts of the task that the draft plan leaves out."""
    understood: list[UnderstoodEntry]
    """How the planner read the task, the assumed entries first; empty once approved."""

    feature: str | None
    """The feature whose drafts wait, like ``F01``; null for a plan of the whole product."""
    stack: PlanStackView | None
    """Set while a draft made for a chosen template or a new stack waits for approval."""
    ui_commit: PlanUiCommit | None
    """Null when approving commits nothing for the UI."""
    run: PlanRunView | None

    @classmethod
    def of(cls, plan: PlanOverview, run: PlanRun | None) -> "PlanView":
        return cls(
            state=plan.state,
            generated_at=plan.generated_at,
            ticket_count=plan.ticket_count,
            total_h=plan.total_h,
            problems=[_view(p) for p in plan.problems],
            warnings=[_view(p) for p in plan.warnings],
            missing_inputs=[
                MissingInput(path=i.path, state=i.state, ticket_ids=list(i.ticket_ids))
                for i in plan.missing_inputs
            ],
            not_built=[
                NotBuiltPart(part=p.part, text=p.text, why=p.why, note=p.note)
                for p in plan.not_built
            ],
            understood=[
                UnderstoodEntry(
                    text=e.text,
                    kind=e.kind,
                    parts=[TaskPart(part=part, text=text) for part, text in e.parts.items()],
                )
                for e in plan.understood
            ],
            feature=plan.feature,
            stack=PlanStackView.of(plan.stack, plan.setup_ticket)
            if plan.stack is not None
            else None,
            ui_commit=PlanUiCommit(
                spec=plan.ui_commit.spec,
                images=list(plan.ui_commit.images),
                folder=plan.ui_commit.folder,
            )
            if plan.ui_commit is not None
            else None,
            run=PlanRunView.of(run) if run is not None else None,
        )


class UiSpecText(BaseModel):
    content: str
    """``UI.md``, exactly as stored (untrusted)."""
    read_only: str | None = None
    """Why it can't be edited now; null when it can."""


class SaveUiSpecText(BaseModel):
    content: str


class UiSpecSection(BaseModel):
    name: str
    text: str
    """Markdown (untrusted), without the heading."""


class UiSpecReference(BaseModel):
    path: str
    mark: str
    """``current`` or ``target``."""


class UiSpecScreen(BaseModel):
    id: str
    status: str
    """``existing``, ``changed`` or ``new``."""
    route: str | None
    references: list[UiSpecReference]
    text: str
    """Markdown (untrusted), without the heading and the fields; may be empty."""


class UiSpecProblem(BaseModel):
    line: int
    message: str


class PlanUiSpec(BaseModel):
    path: str
    summary: str | None
    """``UI spec: 5 screens (4 existing, 1 new), 3 assumptions``; null with ``raw``."""
    no_ui: str | None = None
    """Why the task has no UI; then there are no sections and no screens."""
    sections: list[UiSpecSection] = []
    screens: list[UiSpecScreen] = []
    raw: str | None = None
    """The file's text, only when its errors keep it from being read in parts."""
    problems: list[UiSpecProblem] = []
    """The file's errors, sorted by line."""

    @classmethod
    def of(cls, view: UiSpecView) -> "PlanUiSpec":
        spec = view.spec
        return cls(
            path=str(view.path),
            summary=view.summary,
            no_ui=spec.no_ui if spec else None,
            sections=[
                UiSpecSection(name=section.name, text=without_heading(section.text))
                for section in (spec.shared if spec else ())
            ],
            screens=[
                UiSpecScreen(
                    id=screen.id,
                    status=screen.status,
                    route=screen.route,
                    references=[
                        UiSpecReference(path=ref.path, mark=ref.mark) for ref in screen.references
                    ],
                    text=screen_text(screen),
                )
                for screen in (spec.screens if spec else ())
            ],
            raw=view.raw,
            problems=[UiSpecProblem(line=p.line, message=p.message) for p in view.problems],
        )
