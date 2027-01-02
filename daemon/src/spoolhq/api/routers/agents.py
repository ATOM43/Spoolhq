"""``GET /api/agents``: the agent backends on this machine and Graphify, as
``spool agents`` shows them (token required), and the dev fake runner's scenario when it
is active. Detection never starts an agent.

Per project (T82): ``GET …/agents/models`` suggests models for a backend, and
``POST …/agents/test`` tries one with a single tiny request outside the project."""

from fastapi import APIRouter, Request, Security

from spoolhq.api.errors import ApiError
from spoolhq.api.params import ProjectName, workspace
from spoolhq.api.schemas.agents import (
    AgentsView,
    AgentTest,
    AgentTestResult,
    BackendView,
    GraphifyView,
    ModelSuggestions,
)
from spoolhq.api.security import bearer_scheme
from spoolhq.core.config import home_dir
from spoolhq.services.agents import available_runners, backend_names, effort_problem
from spoolhq.services.agents.suggestions import suggestions
from spoolhq.services.codegraph import status
from spoolhq.services.modelcheck import check_model

router = APIRouter(prefix="/api", dependencies=[Security(bearer_scheme)])


@router.get("/agents")
def agents(request: Request) -> AgentsView:
    return AgentsView(
        backends=[BackendView.of(runner.detect()) for runner in available_runners()],
        graphify=GraphifyView.of(status(home_dir())),
        fake_runner=request.app.state.fake_runner,
    )


def _suggest(backend: str, base_url: str | None) -> ModelSuggestions:
    if backend not in backend_names():
        raise ApiError(422, "validation_error", f"unknown backend {backend!r}", field="backend")
    found = suggestions(backend, base_url or None)
    return ModelSuggestions(
        models=list(found.models), source=found.source, version=found.version, reason=found.reason
    )


def _try(body: AgentTest) -> AgentTestResult:
    if body.effort is not None:
        custom = body.base_url is not None
        if problem := effort_problem(body.backend, body.effort, custom_endpoint=custom):
            raise ApiError(422, "validation_error", problem, field="effort")
    result = check_model(body.backend, body.model, body.base_url, home_dir(), body.effort)
    return AgentTestResult(
        outcome=result.outcome,
        message=result.message,
        model_requested=body.model,
        model_used=result.model_used,
    )


@router.get("/agents/models")
def default_models(backend: str) -> ModelSuggestions:
    """The same suggestions without a project, for the default of new ones."""
    return _suggest(backend, None)


@router.post("/agents/test")
def test_default_model(body: AgentTest) -> AgentTestResult:
    """``…/agents/test`` without a project, for the default of new ones."""
    return _try(body)


@router.get("/projects/{name}/agents/models")
def models(
    name: ProjectName, backend: str, request: Request, base_url: str | None = None
) -> ModelSuggestions:
    """Live from ``base_url``'s models route when given, else the shipped list. A dead
    endpoint is an empty list with a reason, not an error, so the field stays usable."""
    workspace(request, name)
    return _suggest(backend, base_url)


@router.post("/projects/{name}/agents/test")
def test_model(name: ProjectName, body: AgentTest, request: Request) -> AgentTestResult:
    """One minimal request with ``body``'s backend, model and endpoint; writes nothing
    into the project and returns only a fixed message and the model used."""
    workspace(request, name)
    return _try(body)
