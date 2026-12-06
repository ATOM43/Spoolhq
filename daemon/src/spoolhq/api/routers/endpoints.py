"""Custom OpenAI-compatible endpoints in application settings (T78; token required). The
key goes to the OS keychain and is never echoed; endpoints are never written into a
project."""

from fastapi import APIRouter, Security, status
from keyring.errors import KeyringError

from spoolhq.api.errors import ApiError
from spoolhq.api.schemas.endpoints import (
    ContextWindowInput,
    EndpointInput,
    EndpointTest,
    EndpointView,
)
from spoolhq.api.security import bearer_scheme
from spoolhq.core.config import ensure_home
from spoolhq.services.endpoints import (
    Endpoint,
    EndpointError,
    EndpointExistsError,
    EndpointFields,
    EndpointNotFoundError,
    LastTest,
    add_endpoint,
    delete_endpoint,
    list_endpoints,
    record_test,
    set_context_window,
    update_endpoint,
)
from spoolhq.services.endpoints.probe import probe_endpoint
from spoolhq.services.secrets import read_endpoint_key

router = APIRouter(prefix="/api/settings/endpoints", dependencies=[Security(bearer_scheme)])


def _view(endpoint: Endpoint) -> EndpointView:
    return EndpointView(
        **endpoint.model_dump(exclude={"last_test"}),
        key_set=read_endpoint_key(endpoint.name) is not None,
        last_test=endpoint.last_test,
    )


def _fields(body: EndpointInput) -> EndpointFields:
    return EndpointFields(**body.model_dump(include=set(EndpointFields.model_fields)))


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, EndpointExistsError):
        return ApiError(409, "endpoint_exists", str(exc), field="name")
    if isinstance(exc, EndpointNotFoundError):
        return ApiError(404, "not_found", str(exc))
    if isinstance(exc, ValueError):
        return ApiError(422, "validation_error", str(exc), field="key")
    if isinstance(exc, EndpointError):
        return ApiError(409, "config_not_saved", str(exc))
    # Only the exception's type: its text could quote what was stored.
    return ApiError(
        409, "keychain_unavailable", f"cannot use the OS keychain ({type(exc).__name__})"
    )


@router.get("")
def get_endpoints() -> list[EndpointView]:
    try:
        return [_view(endpoint) for endpoint in list_endpoints(ensure_home())]
    except EndpointError as exc:
        raise _error(exc) from None


@router.post("", status_code=status.HTTP_201_CREATED)
def post_endpoint(body: EndpointInput) -> EndpointView:
    try:
        return _view(add_endpoint(ensure_home(), _fields(body), body.key))
    except (EndpointError, ValueError, KeyringError, RuntimeError) as exc:
        raise _error(exc) from None


@router.put("/{name}")
def put_endpoint(name: str, body: EndpointInput) -> EndpointView:
    if body.name != name:
        raise ApiError(422, "validation_error", "an endpoint can't be renamed", field="name")
    try:
        return _view(update_endpoint(ensure_home(), _fields(body), body.key))
    except (EndpointError, ValueError, KeyringError, RuntimeError) as exc:
        raise _error(exc) from None


@router.put("/{name}/context-window")
def put_context_window(name: str, body: ContextWindowInput) -> EndpointView:
    """A model's context window on this endpoint (T84), kept on this machine, not in a
    project; null clears it, so Codex gets no override."""
    try:
        return _view(set_context_window(ensure_home(), name, body.model, body.context_window))
    except (EndpointError, ValueError) as exc:
        raise _error(exc) from None


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_endpoint_route(name: str) -> None:
    """Removes the endpoint and its keychain entry."""
    try:
        delete_endpoint(ensure_home(), name)
    except (EndpointError, KeyringError, RuntimeError) as exc:
        raise _error(exc) from None


@router.post("/test")
def test_endpoint_route(body: EndpointTest) -> LastTest:
    """Reachable and Calls tools against the form's values; kept on the saved endpoint
    when it is the one tested."""
    fields = _fields(body)
    result = probe_endpoint(fields, body.key or read_endpoint_key(fields.name), body.model)
    try:
        record_test(ensure_home(), fields, result)
    except EndpointError as exc:
        raise _error(exc) from None
    return result
