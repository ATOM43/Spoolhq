"""Moving a project's plan: what it would do, and the move (token required)."""

from fastapi import APIRouter, Request, Security

from spoolhq.api.errors import ApiError
from spoolhq.api.params import ProjectName, workspace
from spoolhq.api.schemas.moving import MovePlan, MoveView
from spoolhq.api.security import bearer_scheme
from spoolhq.services.moving import MoveRefused
from spoolhq.services.projects.open_move import Place
from spoolhq.services.runloop import PlanMoves

router = APIRouter(prefix="/api/projects/{name}/plan/move", dependencies=[Security(bearer_scheme)])


@router.get("")
def get_plan_move(name: ProjectName, to: Place, request: Request) -> MoveView:
    """What moving the plan there would commit, and why it can't be done now."""
    workspace(request, name)
    moves: PlanMoves = request.app.state.moves
    return MoveView.of(moves.preview(name, to))


@router.post("", status_code=204)
def move_plan(name: ProjectName, body: MovePlan, request: Request) -> None:
    """Move the plan, or finish a move that was cut short; 409 with the reason, and the plan
    where it was, when it can't be done."""
    workspace(request, name)
    moves: PlanMoves = request.app.state.moves
    try:
        moves.move(name, body.to)
    except MoveRefused as exc:
        raise ApiError(409, "conflict", str(exc)) from exc
