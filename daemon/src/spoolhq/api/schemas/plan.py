"""Request and response models of the plan endpoints."""

from pydantic import BaseModel, Field

from spoolhq.api.schemas.runs import RunView
from spoolhq.services.planner import PlanOverview, PlanState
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

    @classmethod
    def of(cls, plan: PlanOverview) -> "PlanView":
        return cls(
            state=plan.state,
            generated_at=plan.generated_at,
            ticket_count=plan.ticket_count,
            total_h=plan.total_h,
            problems=[_view(p) for p in plan.problems],
            warnings=[_view(p) for p in plan.warnings],
        )
