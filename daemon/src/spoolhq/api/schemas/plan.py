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
from spoolhq.services.scheduler import PlanProblem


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
    ``invalid_ticket``, ``invalid_check`` or, as warnings only, ``unanchored_criteria``,
    ``undeclared_interface``, ``unvalidated_checks`` and ``ui_spec``."""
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
            started_at=run.started_at,
            ended_at=run.ended_at,
        )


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
    ``unvalidated_checks`` and one ``ui_spec``: shown, never blocking approval."""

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
            run=PlanRunView.of(run) if run is not None else None,
        )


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
