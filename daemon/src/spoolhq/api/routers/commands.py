"""Checking a project's stack commands on its last commit (token required). Thin: the work is
``services.creation.CommandChecks``'s."""

from fastapi import APIRouter, Request, Security, status

from spoolhq.api.errors import ApiError, service_errors
from spoolhq.api.params import ProjectName, workspace
from spoolhq.api.schemas.commands import CheckCommands, CommandsCheckView
from spoolhq.api.security import bearer_scheme
from spoolhq.services.creation import CheckRefused, CommandChecks, CreationError

router = APIRouter(
    prefix="/api/projects/{name}/commands/check", dependencies=[Security(bearer_scheme)]
)


def _checks(name: str, request: Request) -> CommandChecks:
    workspace(request, name)
    checks: CommandChecks = request.app.state.command_checks
    return checks


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def check_commands(name: ProjectName, body: CheckCommands, request: Request) -> CommandsCheckView:
    """Run the commands once in a temporary copy of the last commit, without a shell and with
    the gates' environment and timeouts. 409 while something else works on the project or its
    commands aren't confirmed."""
    checks = _checks(name, request)
    with service_errors():
        try:
            return CommandsCheckView.of(checks.start(name, body.commands))
        except CreationError as exc:
            raise ApiError(422, "validation_error", exc.message, field=exc.field) from exc
        except CheckRefused as exc:
            raise ApiError(409, "conflict", str(exc)) from exc


@router.get("")
def get_commands_check(name: ProjectName, request: Request) -> CommandsCheckView | None:
    """The latest check since the daemon started; null when there was none."""
    check = _checks(name, request).get(name)
    return None if check is None else CommandsCheckView.of(check)


@router.post("/cancel")
def cancel_commands_check(name: ProjectName, request: Request) -> CommandsCheckView | None:
    """Stop the check; answers once its copy is removed (at most 15 s)."""
    check = _checks(name, request).cancel(name)
    return None if check is None else CommandsCheckView.of(check)
