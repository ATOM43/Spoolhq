"""Daemon settings and secrets (token required). A secret's value is write-only: it goes
to the OS keychain and is never echoed, logged or written to a file."""

from fastapi import APIRouter, Request, Security, status
from keyring.errors import KeyringError

from spoolhq.api.errors import ApiError
from spoolhq.api.params import settings
from spoolhq.api.schemas.settings import (
    AgentDefaultsUpdate,
    DaemonSettings,
    SecretTest,
    SecretValue,
    SecretView,
)
from spoolhq.api.security import bearer_scheme
from spoolhq.core.config import (
    AgentDefaults,
    ConfigError,
    DesktopSettings,
    config_path,
    ensure_home,
)
from spoolhq.core.config_file import set_value
from spoolhq.services.secrets import (
    SECRETS,
    SecretName,
    delete_secret,
    secret_status,
    store_secret,
)
from spoolhq.services.secrets.check import check_secret

router = APIRouter(prefix="/api/settings", dependencies=[Security(bearer_scheme)])


@router.get("")
def get_settings(request: Request) -> DaemonSettings:
    current = settings(request)
    secrets: dict[str, SecretView] = {}
    for name in SECRETS:
        found = secret_status(name)
        secrets[name] = SecretView(set=found.set, source=found.source)
    return DaemonSettings(
        host=current.host,
        port=current.port,
        log_level=current.log_level,
        projects_dir=str(current.projects_dir),
        worktrees_dir=str(current.worktrees_dir),
        allowed_origins=current.allowed_origins,
        secrets=secrets,
        desktop=current.desktop,
    )


@router.put("/desktop")
def put_desktop(request: Request, body: DesktopSettings) -> DesktopSettings:
    """Save the ``[desktop]`` keys sent to ``config.toml``; the desktop app reads it there.

    Keys left out of the body keep their current value."""
    ensure_home()
    sent = {key: getattr(body, key) for key in sorted(body.model_fields_set)}
    try:
        for key, value in sent.items():
            set_value(config_path(), "desktop", key, value)
    except (ConfigError, OSError) as exc:
        raise ApiError(409, "config_not_saved", str(exc)) from None
    desktop = settings(request).desktop.model_copy(update=sent)
    request.app.state.settings = settings(request).model_copy(update={"desktop": desktop})
    return desktop


@router.get("/agents")
def get_agent_defaults(request: Request) -> AgentDefaults:
    """The backend and model a new project starts with."""
    return settings(request).agents


@router.put("/agents")
def put_agent_defaults(request: Request, body: AgentDefaultsUpdate) -> AgentDefaults:
    """Save ``[agents]`` in ``config.toml``, both keys (null takes one out). Existing
    projects keep what they have."""
    ensure_home()
    try:
        for key, value in body.model_dump().items():
            set_value(config_path(), "agents", key, value)
    except (ConfigError, OSError) as exc:
        raise ApiError(409, "config_not_saved", str(exc)) from None
    defaults = AgentDefaults(**body.model_dump())
    request.app.state.settings = settings(request).model_copy(update={"agents": defaults})
    return defaults


def _keychain_error(exc: Exception) -> ApiError:
    # Only the exception's type: its text could quote what was stored.
    return ApiError(
        409, "keychain_unavailable", f"cannot use the OS keychain ({type(exc).__name__})"
    )


@router.put("/secrets/{secret}", status_code=status.HTTP_204_NO_CONTENT)
def put_secret(secret: SecretName, body: SecretValue) -> None:
    try:
        store_secret(secret, body.value)
    except ValueError as exc:
        raise ApiError(422, "validation_error", "the value is empty", field="value") from exc
    except (KeyringError, RuntimeError) as exc:
        raise _keychain_error(exc) from None


@router.delete("/secrets/{secret}", status_code=status.HTTP_204_NO_CONTENT)
def delete_secret_route(secret: SecretName) -> None:
    try:
        delete_secret(secret)
    except (KeyringError, RuntimeError) as exc:
        raise _keychain_error(exc) from None


@router.post("/secrets/{secret}/test")
def check_secret_route(secret: SecretName) -> SecretTest:
    """One read-only call to the provider with the stored secret; the value stays here."""
    result = check_secret(secret)
    return SecretTest(ok=result.ok, message=result.message)
