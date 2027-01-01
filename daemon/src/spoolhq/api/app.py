"""The daemon's FastAPI application."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

import spoolhq
from spoolhq.api import errors
from spoolhq.api.agents_problem import AgentsProblems
from spoolhq.api.routers import agents as agents_router
from spoolhq.api.routers import (
    audit,
    commands,
    context,
    deletion,
    drafts,
    endpoints,
    events,
    features,
    github,
    health,
    jobs,
    moving,
    plan,
    projects,
    repos,
    runs,
    shutdown,
    templates,
    tickets,
    tracker,
    ui_references,
    ui_screens,
    version,
)
from spoolhq.api.routers import settings as settings_router
from spoolhq.api.schemas.events import EVENT_DATA_MODELS
from spoolhq.api.security import LocalOnlyMiddleware
from spoolhq.api.worktrees import check_git, recover_all_integrations, recover_all_worktrees
from spoolhq.core.auth import load_or_create_token
from spoolhq.core.config import Settings, ensure_home, home_dir
from spoolhq.services.creation import CommandChecks, CreationJobs
from spoolhq.services.deletion import Folders, delete_leftovers
from spoolhq.services.moving import finish_open_moves
from spoolhq.services.runloop import (
    Agents,
    AuditJobs,
    DescribeJobs,
    DraftJobs,
    GitHubPoller,
    Integrator,
    PlanJobs,
    PlanMoves,
    ProjectDeletions,
    RunLoop,
    publish_at_start,
    restore_paused,
)
from spoolhq.services.runs import RunRegistry
from spoolhq.services.tracker.sync import TrackerSync

logger = logging.getLogger("spoolhq.daemon")


def create_app(
    settings: Settings,
    *,
    token: str | None = None,
    daemon_instance: str | None = None,
    agents: Agents | None = None,
    integrator: Integrator | None = None,
    fake_runner: str | None = None,
    tracker_transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    """Build the app. Without ``token``, the one in the home folder is used (or created).

    On startup the app finishes deletions a stopped daemon left behind, opens every
    workspace's run log and recovers the runs a previous
    daemon left active (``app.state.runs``), under a fresh ``daemon_instance`` unless
    one is given; then it checks git, finishes moves of a plan that were cut short
    (``services/moving``), finishes or undoes interrupted integrations
    (``app.state.integration_recovery``), removes the worktrees those runs left behind
    (``app.state.worktree_recovery``), and starts the run loop (``app.state.runloop``)
    with ``agents`` (default: each project's ``agents.*`` backends) and
    ``integrator`` (default: ``Delivery``, local or to ``git.remote``; ``run.integration:
    hold`` per project), which takes back the runs that were paused.
    Plan generation runs beside it (``app.state.plans``, with ``agents.planner``), and
    so does the poller of open GitHub pull requests (``app.state.github``, every 60 s),
    and the tracker sync (``app.state.tracker``, its thread started once a project has a
    ``tracker`` block; ``tracker_transport`` replaces its HTTP transport in tests).
    On shutdown the loop stops its agents and leaves their runs for the next startup's
    recovery; paused runs stay paused. The caller must hold the daemon single-instance
    lock while it runs.
    ``fake_runner`` names the dev scenario ``agents`` replay, for ``GET /api/agents``.
    """
    if token is None:
        token = load_or_create_token(ensure_home())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        instance = daemon_instance or uuid4().hex
        folders = Folders(settings.projects_dir, settings.worktrees_dir, home_dir())
        delete_leftovers(folders)
        registry = RunRegistry.start(settings.projects_dir, daemon_instance=instance)
        logger.info(
            "run logs open",
            extra={"daemon_instance": instance, "projects": registry.projects},
        )
        app.state.daemon_instance = instance
        app.state.runs = registry
        try:
            check_git()
            # Before anything of the project runs, and before a recovery reads its plan.
            finish_open_moves(settings.projects_dir, lambda name: registry.get(name).run_log)
            app.state.integration_recovery = recover_all_integrations(
                settings.projects_dir, settings.worktrees_dir, registry
            )
            app.state.worktree_recovery = recover_all_worktrees(
                settings.projects_dir, settings.worktrees_dir, registry
            )
            app.state.runloop = RunLoop(
                registry,
                projects_dir=settings.projects_dir,
                worktrees_dir=settings.worktrees_dir,
                home=home_dir(),
                agents=agents,
                integrator=integrator,
            )
            publish_at_start(registry.projects, settings.projects_dir)
            restore_paused(app.state.runloop)  # before the poller can start a run
            app.state.github = GitHubPoller(app.state.runloop, registry)
            app.state.github.start()
            app.state.tracker = TrackerSync(
                registry, projects_dir=settings.projects_dir, transport=tracker_transport
            )
            app.state.tracker.start_if_needed()
            app.state.plans = PlanJobs(
                registry,
                projects_dir=settings.projects_dir,
                home=home_dir(),
                runner=(agents.planner or agents.implementer) if agents else None,
            )
            app.state.drafts = DraftJobs(
                registry,
                projects_dir=settings.projects_dir,
                home=home_dir(),
                loop=app.state.runloop,
                plans=app.state.plans,
                runner=(agents.planner or agents.implementer) if agents else None,
            )
            app.state.descriptions = DescribeJobs(
                registry,
                projects_dir=settings.projects_dir,
                home=home_dir(),
                loop=app.state.runloop,
                plans=app.state.plans,
                drafts=app.state.drafts,
                runner=(agents.planner or agents.implementer) if agents else None,
            )
            app.state.creation = CreationJobs(
                projects_dir=settings.projects_dir,
                worktrees_dir=settings.worktrees_dir,
                home=home_dir(),
                deleting=registry.held,
                add_plan=lambda project: app.state.moves.add(project),
            )
            app.state.command_checks = CommandChecks(
                projects_dir=settings.projects_dir,
                worktrees_dir=settings.worktrees_dir,
                blocked=lambda project: (
                    registry.why_held(project)
                    or ("a run is going on" if app.state.runloop.active(project) else None)
                    or (
                        "the project is being created"
                        if app.state.creation.running(project)
                        else None
                    )
                ),
            )
            app.state.deletions = ProjectDeletions(
                registry,
                folders,
                loop=app.state.runloop,
                plans=app.state.plans,
                drafts=app.state.drafts,
                descriptions=app.state.descriptions,
                creation=app.state.creation,
                checks=app.state.command_checks,
                github=app.state.github,
                tracker=app.state.tracker,
                close_streams=app.state.streams.close_project,
            )
            app.state.moves = PlanMoves(registry, settings.projects_dir, app.state.deletions)
            app.state.audits = AuditJobs(
                registry,
                app.state.deletions,
                projects_dir=settings.projects_dir,
                worktrees_dir=settings.worktrees_dir,
                home=home_dir(),
                runner=(agents.planner or agents.implementer) if agents else None,
            )
            try:
                yield
            finally:
                app.state.audits.close()
                app.state.creation.close()
                app.state.command_checks.close()
                app.state.streams.close_all()
                app.state.descriptions.close()
                app.state.drafts.close()
                app.state.plans.close()
                app.state.github.close()
                app.state.tracker.close()
                app.state.runloop.close()
        finally:
            registry.close()

    app = FastAPI(
        title="SpoolHQ daemon",
        version=spoolhq.__version__,
        lifespan=lifespan,
        responses={"default": {"model": errors.ErrorResponse, "description": "An error."}},
    )
    app.state.settings = settings
    app.state.token = token
    app.state.fake_runner = fake_runner
    app.state.streams = events.EventStreams()
    app.state.agents_problems = AgentsProblems()
    # Set by `spool serve` to stop uvicorn; POST /api/shutdown calls it.
    app.state.request_exit = None
    errors.install(app)
    for module in (
        health,
        version,
        projects,
        commands,
        context,
        audit,
        deletion,
        moving,
        repos,
        jobs,
        drafts,
        tickets,
        runs,
        plan,
        features,
        ui_references,
        ui_screens,
        github,
        tracker,
        agents_router,
        settings_router,
        endpoints,
        shutdown,
        templates,
        events,
    ):
        app.include_router(module.router)
    app.add_middleware(LocalOnlyMiddleware, port=settings.port, token=token)
    app.openapi = lambda: _openapi(app)  # type: ignore[method-assign]
    return app


def _openapi(app: FastAPI) -> dict[str, Any]:
    """The schema plus the event stream's message models, which no route returns."""
    if app.openapi_schema is None:
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for model in EVENT_DATA_MODELS:
            found = model.model_json_schema(ref_template="#/components/schemas/{model}")
            components.update(found.pop("$defs", {}))
            components[model.__name__] = found
        app.openapi_schema = schema
    return app.openapi_schema
