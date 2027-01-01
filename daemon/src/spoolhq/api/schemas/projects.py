"""Request and response models of the project, settings and spec endpoints."""

from typing import Any, Literal

from pydantic import BaseModel, Field

from spoolhq.api.schemas.runs import RunView
from spoolhq.services.creation import CreateProject, StackCommands
from spoolhq.services.projects import ContextState
from spoolhq.services.projects.commands_check import FailedCheck
from spoolhq.services.projects.open_move import Place

__all__ = ["CreateProject", "StackCommands"]  # the request model lives in the service


class SettingsProblem(BaseModel):
    """The first problem of a ``project.yaml`` that doesn't load."""

    file: str
    """The file's absolute path."""
    field: str | None
    """The dotted path of the setting, like ``merge_policy.max_diff_lines``; null for a
    problem with the whole file (unreadable, not YAML, empty)."""
    message: str


class UsageTotal(BaseModel):
    """Usage over every attempt of the project, planner included."""

    tokens: int = 0
    """Tokens of the attempts that reported no cost (subscription backends)."""
    cost_usd: float | None = None
    """The summed cost of the attempts that reported one (API-key backends); null if none."""


class ProjectSummary(BaseModel):
    name: str
    done: int
    """Tickets in status ``done``."""
    total: int
    """Valid tickets of the plan."""
    run_state: str
    """The active run's status (``running``, ``paused``), ``creating`` while a creation
    job holds the project (see ``job_id``), ``cleanup_failed`` when a failed or cancelled
    creation left paths behind (see ``left``), else ``idle``."""
    needs_you: int
    """Tickets waiting for a person: ``awaiting_approval`` or ``blocked``."""
    latest_seq: int = 0
    """The newest stored event's ``seq`` (0 if none), read before the rest of this answer:
    subscribe with ``since=latest_seq`` to get every later change without a replay."""
    draft: int = 0
    """Tickets in status ``draft``: the plan waits for approval."""
    remaining_h: float = 0
    """Estimated hours of the tickets not done (0 for an invalid plan)."""
    has_spec: bool = False
    """``CONTEXT.md`` exists, isn't blank, and isn't a draft from the code that waits for the
    user."""
    template: str | None = None
    """The stack template the repository was generated from; null for an existing repo."""
    unattended: bool = False
    """``run.unattended`` is on: the run grants the pauses that only ask a person."""
    run: RunView | None = None
    """The active run, else the latest one; null before the first run or while
    ``settings_error`` is set."""
    run_step: str | None = None
    """The phase ``run`` is on or ended in (``implement``, ``gates``, ``review``, …)."""
    last_activity: str | None = None
    """When the latest event was written; null before the first one."""
    usage: UsageTotal = Field(default_factory=UsageTotal)
    settings_error: SettingsProblem | None = None
    """Set when ``project.yaml`` doesn't load; the project is listed anyway."""
    job_id: str | None = None
    """While ``run_state`` is ``creating`` or ``cleanup_failed``: the creation job.
    Nothing else is read then, so the other fields keep their defaults."""
    left: list[str] = Field(default_factory=list)
    """For ``cleanup_failed``: the paths the rollback couldn't delete. Listed for an
    hour after the job ended, or until ``POST /api/jobs/{id}/dismiss``."""


class IdleView(BaseModel):
    """Why no ticket can run now (``spool run next`` says the same)."""

    code: Literal[
        "all_done",
        "running",
        "awaiting_approval",
        "blocked",
        "waiting",
        "plan_not_approved",
        "invalid_plan",
        "no_commands",
    ]
    ticket_ids: list[str]
    message: str


class ConfirmChange(BaseModel):
    """One value, as text with every invisible character written out (``\\u{202e}``)."""

    name: str
    before: str | None
    """Null: it wasn't set, or nothing was confirmed before."""
    after: str | None
    """Null: it was removed."""


class Confirmation(BaseModel):
    """What the repository's plan makes this machine do, to be checked by the user."""

    hash: str
    """Send it back with ``POST /api/projects/{name}/confirm``."""
    first: bool
    """Nothing was confirmed before: ``changes`` has every value that is set."""
    changes: list[ConfirmChange]


class Confirm(BaseModel):
    hash: str = Field(max_length=64)
    """Of what was shown."""


class PlanState(BaseModel):
    """Where the project's plan is, also when its settings don't load."""

    place: Place
    open_move: Place | None
    """Where a move that was cut short was going: nothing of the project runs until moving
    there again finished it. Null while a move is going on."""
    gone: bool
    """The plan should be in the repository, and the default branch has none."""
    stayed: str | None = None
    """Why the plan is only on this machine although the user had chosen the repository;
    untrusted. Null once it was moved there or the user dismissed it."""


class ContextBrief(BaseModel):
    """``GET /api/projects/{name}/context`` has the rest."""

    state: ContextState
    offered: bool
    """SpoolHQ can draft it from the code."""
    described: bool
    """It was drafted from the code, so no plan can be generated from it."""


class WaitingCommands(BaseModel):
    """Commands that existing code gets from a ticket which isn't merged yet."""

    ticket: str
    commands: list[str]
    """``install``, ``lint``, ``test``, ``lock``: those that are still the ticket's."""


class ProjectDetail(ProjectSummary):
    repo: str | None
    """Null while ``settings_error`` is set (as are ``default_branch`` and ``remote``)."""
    default_branch: str | None
    remote: str | None
    invalid_tickets: int
    """Ticket files that don't load (``spool plan check`` lists them)."""
    plan: PlanState
    next_ticket: str | None = None
    """The ticket ``run/next`` would start; null when none can run (see ``idle``)."""
    ready: int = 0
    """How many tickets could start now: ``ready``, with every dependency done."""
    unblock_queued: int = 0
    """Blocked tickets that wait for their turn; ``run/all`` takes them first."""
    idle: IdleView | None = None
    """Why nothing can run; null when ``next_ticket`` is set, there are no tickets, or the
    project first needs a plan that chooses its stack."""
    setup_refusal: str | None = None
    """Why no plan can set up the commands of a project that has code and no test command; the
    user has to set that in the settings. Null when nothing is in the way."""
    waiting_commands: WaitingCommands | None = None
    agents_problem: str | None = None
    """Why one of its roles can't start, such as no model, by the check a run makes; null
    when all can. At most 20 s old."""
    confirmation: Confirmation | None = None
    """Set while the repository's commands aren't confirmed: nothing of the project runs."""
    commands_check: list[FailedCheck] = Field(default_factory=list)
    """The stack commands, as they are now, that failed when they were last checked on their
    own: a ticket can't pass until they do."""
    tags_problem: str | None = None
    """Tags of merged tickets that aren't on the remote yet; null when all are."""
    first_plan: bool = False
    """The next plan is the one of the whole product. False once a ticket is approved, and for
    a project that had code before SpoolHQ: its work starts from a feature."""
    context: ContextBrief | None = None
    """What ``CONTEXT.md`` is worth; null while the project can't be read."""
    needs_model: bool = False
    """A role on its default backend has no model, which the user's default
    (``/api/settings/agents``) can set."""


class JobStarted(BaseModel):
    job_id: str
    """Poll ``GET /api/jobs/{job_id}`` while it runs."""


class SettingsFile(BaseModel):
    settings: dict[str, Any]
    """``project.yaml`` as data, validated by the project model."""


class SpecFile(BaseModel):
    content: str = Field(max_length=900_000)
    """``CONTEXT.md``, exactly as stored."""
