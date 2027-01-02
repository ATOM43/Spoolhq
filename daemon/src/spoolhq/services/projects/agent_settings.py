"""``project.yaml``'s ``agents`` section: each role's backend, model, effort and endpoint name."""

import re
from typing import Annotated, Literal, Self, get_args
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_serializer,
    model_validator,
)
from pydantic_core import InitErrorDetails

from spoolhq.core.config import home_dir
from spoolhq.services.agents import (
    ENDPOINT_NAME,
    READ_ONLY_SHELL,
    AgentRunner,
    backend_names,
    effort_problem,
    make_runner,
)

Role = Literal["planner", "implementer", "reviewer"]
ROLES: tuple[Role, ...] = get_args(Role)
READ_ONLY_ROLES: tuple[Role, ...] = ("planner", "reviewer")
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Budget(_Strict):
    usd: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    tokens: int | None = Field(default=None, gt=0)


def _check_base_url(value: str) -> str:
    """http(s) only, plain http only to this machine, and no credentials in the URL."""
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError as exc:
        raise ValueError(f"{value!r} is not a valid URL") from exc
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"{value!r} must be an http or https URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("must not contain a username or password")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK_HOSTS:
        raise ValueError(f"{value!r}: plain http is allowed only for localhost; use https")
    return value


def _check_backend(value: str) -> str:
    names = backend_names()
    if value not in names:
        raise ValueError(f"unknown backend {value!r}; expected one of: {', '.join(names)}")
    return value


BackendName = Annotated[str, AfterValidator(_check_backend)]
USE_DEFAULT = "default"
"""A role's ``backend: default``: the role uses ``agents.default``."""

_MODEL_NAME = re.compile(r"[A-Za-z0-9._:/@][A-Za-z0-9._:/@-]{0,99}")


def _check_model(value: str) -> str:
    """1 to 100 of ``A-Z a-z 0-9 . _ : / @ -``, not starting with ``-``, so a model name
    passed as its own argument can never read as a command-line flag."""
    if not _MODEL_NAME.fullmatch(value):
        raise ValueError(
            "must be 1 to 100 characters from A-Z a-z 0-9 . _ : / @ - and not start with -"
        )
    return value


ModelName = Annotated[str, AfterValidator(_check_model)]
ModelSource = Literal["role", "backend", "default"]


class BackendSettings(_Strict):
    """A custom endpoint and model for one backend, e.g. a local Ollama server."""

    base_url: Annotated[str, AfterValidator(_check_base_url)] | None = None
    model: ModelName | None = None


class RoleSettings(_Strict):
    """A role's backend, its own model, its effort level and an endpoint's name (T84: never its
    URL or key), all optional. Written back as the plain backend name when it has none."""

    backend: Annotated[str, AfterValidator(lambda v: _role_backend(v))] = USE_DEFAULT
    model: ModelName | None = None
    effort: str | None = None
    """Checked by ``Agents``, which knows the backend the role really uses (T176)."""
    endpoint: Annotated[str, StringConstraints(pattern=f"^{ENDPOINT_NAME.pattern}$")] | None = None

    @model_serializer
    def _dump(self) -> str | dict[str, str]:
        data = {"backend": self.backend} if "backend" in self.model_fields_set else {}
        keys = ("model", "effort", "endpoint")
        data |= {k: v for k in keys if (v := getattr(self, k)) is not None}
        return self.backend if set(data) == {"backend"} else data


def _role_backend(value: str) -> str:
    return value if value == USE_DEFAULT else _check_backend(value)


def _role_from_name(value: object) -> object:
    """``reviewer: codex-cli`` is ``{backend: codex-cli}``; a bad name names the role."""
    return {"backend": _role_backend(value)} if isinstance(value, str) else value


RoleField = Annotated[RoleSettings | None, BeforeValidator(_role_from_name)]


class Agents(_Strict):
    default: BackendName = "claude-code-cli"
    planner: RoleField = None
    implementer: RoleField = None
    reviewer: RoleField = None
    backends: dict[BackendName, BackendSettings] = Field(default_factory=dict)
    budget_per_ticket: Budget | None = None

    @model_validator(mode="after")
    def _check_efforts(self) -> Self:
        errors: list[InitErrorDetails] = []
        for role in ROLES:
            if (effort := self.effort_for(role)) is None:
                continue
            name = self.backend_for(role)
            backend = self.backends.get(name, BackendSettings())
            custom = getattr(self, role).endpoint is not None or backend.base_url is not None
            if problem := effort_problem(name, effort, custom_endpoint=custom):
                errors.append(
                    InitErrorDetails(
                        type="value_error",
                        loc=(role, "effort"),
                        input=effort,
                        ctx={"error": ValueError(problem)},
                    )
                )
        if errors:
            raise ValidationError.from_exception_data("Agents", errors)
        return self

    def backend_for(self, role: Role) -> str:
        """The role's backend: its override, or ``default``."""
        settings: RoleSettings | None = getattr(self, role)
        if settings is None or settings.backend == USE_DEFAULT:
            return self.default
        return settings.backend

    def model_for(self, role: Role) -> tuple[str | None, ModelSource]:
        """The role's model and where it comes from: the role's own, else its backend's,
        else none (the backend's own default)."""
        settings: RoleSettings | None = getattr(self, role)
        if settings is not None and settings.model is not None:
            return settings.model, "role"
        backend = self.backends.get(self.backend_for(role))
        if backend is not None and backend.model is not None:
            return backend.model, "backend"
        return None, "default"

    def effort_for(self, role: Role) -> str | None:
        """The role's effort level, or None for its model's default."""
        settings: RoleSettings | None = getattr(self, role)
        return None if settings is None else settings.effort

    def runner_for(self, role: Role) -> AgentRunner:
        """The role's runner via its endpoint (resolved here) or its backend's ``base_url``."""
        name = self.backend_for(role)
        if (endpoint := getattr(getattr(self, role), "endpoint", None)) is not None:
            from spoolhq.services.endpoints.resolve import endpoint_runner  # noqa: PLC0415 - a cycle

            return endpoint_runner(home_dir(), name, endpoint, self.model_for(role)[0])
        backend = self.backends.get(name, BackendSettings())
        return make_runner(
            name,
            base_url=backend.base_url,
            model=self.model_for(role)[0],
            effort=self.effort_for(role),
        )

    def shell_warnings(self) -> list[str]:
        """A warning for each read-only role on a backend whose agent has a shell."""
        return [
            f"warning: the {role} uses {name}, which can run read-only shell commands "
            "(Claude Code's has no shell)"
            for role in READ_ONLY_ROLES
            if (name := self.backend_for(role)) in READ_ONLY_SHELL
        ]
