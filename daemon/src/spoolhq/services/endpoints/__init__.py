"""Custom OpenAI-compatible endpoints, defined once per machine in application settings
(T78): ``<home>/endpoints.yaml``, one entry per endpoint, kept with ruamel.yaml's round
trip like ``project.yaml``. A project will only name an endpoint (T84), so no URL or key
is ever written into a project. Each endpoint's API key lives in the OS keychain under
``endpoint-key:<name>`` (``services/secrets``), never in this file.
"""

import ipaddress
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError

from spoolhq.services.agents import endpoint as codex_ids
from spoolhq.services.projects.yaml_io import dump, loader, merge, to_node, to_plain, write_atomic
from spoolhq.services.secrets import delete_endpoint_key, store_endpoint_key

FILE_NAME = "endpoints.yaml"
WireApi = Literal["chat", "responses"]
DEFAULT_WIRE_API: WireApi = "responses"
"""Codex 0.166.0 refuses ``wire_api = "chat"`` at startup (decision 606)."""
NAME = codex_ids.ENDPOINT_NAME
"""T84 derives a Codex provider id from the name, so only these characters."""
MAX_CONTEXT_WINDOW = 10_000_000
MAX_URL = 2000
# The base URL will reach Codex as `-c key=value`, which Codex parses as TOML: a quote,
# backslash, `#` or line break could close the value and open another config key. Refusing
# them here is the first of two defences (T84 escapes as the second); do not relax it.
FORBIDDEN_URL_CHARS = frozenset("\"'\\#` ")


class EndpointError(Exception):
    """The endpoints file can't be read or written, or a change to it is refused."""


class EndpointExistsError(EndpointError):
    pass


class EndpointNotFoundError(EndpointError):
    pass


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_base_url(value: str) -> str:
    """``value`` if it is a plain http(s) API root, else ValueError saying why."""
    if len(value) > MAX_URL:
        raise ValueError(f"the base URL is longer than {MAX_URL} characters")
    bad = next((c for c in value if ord(c) < 32 or ord(c) == 127 or c in FORBIDDEN_URL_CHARS), None)
    if bad is not None:
        raise ValueError(f"the base URL may not contain {bad!r}")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"}:
        raise ValueError("the base URL must start with http:// or https://")
    if "@" in parts.netloc:
        raise ValueError("the base URL may not carry a user name or password; store the key")
    try:
        parts.port  # noqa: B018 - raises on a malformed port
    except ValueError as exc:
        raise ValueError("the base URL has an invalid port") from exc
    if not parts.hostname:
        raise ValueError("the base URL has no host")
    if parts.scheme == "http" and not is_loopback(parts.hostname):
        raise ValueError(
            "plain http is allowed only on localhost (localhost, 127.0.0.1 or ::1); use https"
        )
    return value


class EndpointFields(BaseModel):
    """What a user defines: the API key is not a field (it goes to the keychain)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="Unique handle a project names: 1-40 of a-z 0-9 _ -")
    base_url: str = Field(description="The API root, e.g. http://127.0.0.1:8080/v1")
    wire_api: WireApi = DEFAULT_WIRE_API
    label: str | None = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not NAME.fullmatch(value):
            raise ValueError("the name may hold only a-z, 0-9, _ and -, at most 40 characters")
        # Always false with today's `spoolhq_` prefix; kept so a new prefix can't reach Codex
        # with a built-in id, which it refuses at startup (T84).
        if codex_ids.provider_id(value) in codex_ids.RESERVED_PROVIDER_IDS:
            raise ValueError(f"the name {value!r} would override Codex's built-in provider")
        return value

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, value: str) -> str:
        return check_base_url(value)

    @field_validator("label")
    @classmethod
    def _label(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None


class ProbeResult(BaseModel):
    passed: bool
    message: str


class LastTest(BaseModel):
    """The last Test, kept so Settings (and T84's dropdown) can show it without probing."""

    at: datetime
    reachable: ProbeResult
    calls_tools: ProbeResult
    models: list[str] | None = None
    """The names the endpoint listed; None when it lists none."""


class Endpoint(EndpointFields):
    last_test: LastTest | None = None
    context_windows: dict[str, int] = Field(default_factory=dict)
    """Model -> its context window on this server, set from a project's Settings (T84) and
    passed to Codex, which otherwise falls back on its own default for an unknown model."""


_lock = threading.Lock()


def endpoints_path(home: Path) -> Path:
    return home / FILE_NAME


def _load(home: Path) -> CommentedMap:
    path = endpoints_path(home)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return CommentedMap()
    except (OSError, UnicodeDecodeError) as exc:
        raise EndpointError(f"cannot read {path}: {exc}") from exc
    try:
        doc = loader().load(text)
    except YAMLError as exc:
        raise EndpointError(f"{path} is not valid YAML: {exc}") from exc
    if doc is None:
        return CommentedMap()
    if not isinstance(doc, CommentedMap) or not isinstance(doc.get("endpoints", []), list):
        raise EndpointError(f"{path} must hold `endpoints:`, a list")
    return doc


def _entries(doc: CommentedMap) -> CommentedSeq:
    if "endpoints" not in doc:
        doc["endpoints"] = CommentedSeq()
    entries: CommentedSeq = doc["endpoints"]
    return entries


def _parse(home: Path, entry: Any) -> Endpoint:
    try:
        return Endpoint.model_validate(to_plain(entry))
    except ValidationError as exc:
        raise EndpointError(f"{endpoints_path(home)}: {exc.errors()[0]['msg']}") from exc


def _index(entries: CommentedSeq, name: str) -> int | None:
    return next(
        (
            i
            for i, entry in enumerate(entries)
            if isinstance(entry, dict) and entry.get("name") == name
        ),
        None,
    )


def _save(home: Path, doc: CommentedMap) -> None:
    try:
        write_atomic(endpoints_path(home), dump(doc))
    except OSError as exc:
        raise EndpointError(f"cannot write {endpoints_path(home)}: {exc}") from exc


def _data(endpoint: Endpoint) -> dict[str, Any]:
    data = endpoint.model_dump(mode="json", exclude_none=True)
    if not data["context_windows"]:
        del data["context_windows"]
    return data


def list_endpoints(home: Path) -> list[Endpoint]:
    with _lock:
        return [_parse(home, entry) for entry in _entries(_load(home))]


def get_endpoint(home: Path, name: str) -> Endpoint:
    found = next((e for e in list_endpoints(home) if e.name == name), None)
    if found is None:
        raise EndpointNotFoundError(f"no endpoint named {name!r} is defined")
    return found


def add_endpoint(home: Path, fields: EndpointFields, key: str | None) -> Endpoint:
    """Add a new endpoint (and its key); refused if the name is taken."""
    endpoint = Endpoint(**fields.model_dump())
    with _lock:
        doc = _load(home)
        entries = _entries(doc)
        if _index(entries, endpoint.name) is not None:
            raise EndpointExistsError(f"an endpoint named {endpoint.name!r} already exists")
        if key is not None:
            store_endpoint_key(endpoint.name, key)
        entries.append(to_node(_data(endpoint)))
        _save(home, doc)
    return endpoint


def update_endpoint(home: Path, fields: EndpointFields, key: str | None) -> Endpoint:
    """Change an endpoint's fields (the name is its identity); a new URL or wire API
    drops the last test, which no longer describes it. ``key`` None keeps the stored one."""
    with _lock:
        doc = _load(home)
        entries = _entries(doc)
        index = _index(entries, fields.name)
        if index is None:
            raise EndpointNotFoundError(f"no endpoint named {fields.name!r} is defined")
        current = _parse(home, entries[index])
        same = (current.base_url, current.wire_api) == (fields.base_url, fields.wire_api)
        endpoint = Endpoint(
            **fields.model_dump(),
            last_test=current.last_test if same else None,
            context_windows=current.context_windows,
        )
        if key is not None:
            store_endpoint_key(endpoint.name, key)
        merge(entries[index], _data(endpoint))
        _save(home, doc)
    return endpoint


def delete_endpoint(home: Path, name: str) -> None:
    """Remove the endpoint and its keychain entry."""
    with _lock:
        doc = _load(home)
        entries = _entries(doc)
        index = _index(entries, name)
        if index is None:
            raise EndpointNotFoundError(f"no endpoint named {name!r} is defined")
        delete_endpoint_key(name)
        del entries[index]
        _save(home, doc)


def record_test(home: Path, fields: EndpointFields, result: LastTest) -> bool:
    """Keep ``result`` on the saved endpoint it describes (same name, URL and wire API);
    False when there is none, as when an unsaved form was tested."""
    with _lock:
        doc = _load(home)
        entries = _entries(doc)
        index = _index(entries, fields.name)
        if index is None:
            return False
        current = _parse(home, entries[index])
        if (current.base_url, current.wire_api) != (fields.base_url, fields.wire_api):
            return False
        merge(entries[index], _data(current.model_copy(update={"last_test": result})))
        _save(home, doc)
    return True


def set_context_window(home: Path, name: str, model: str, tokens: int | None) -> Endpoint:
    """Set (or with None clear) ``model``'s context window on endpoint ``name``."""
    if tokens is not None and not 0 < tokens <= MAX_CONTEXT_WINDOW:
        raise ValueError(f"the context window must be 1 to {MAX_CONTEXT_WINDOW:,} tokens")
    if not 0 < len(model) <= 100:
        raise ValueError("the model name must be 1 to 100 characters")
    with _lock:
        doc = _load(home)
        entries = _entries(doc)
        index = _index(entries, name)
        if index is None:
            raise EndpointNotFoundError(f"no endpoint named {name!r} is defined")
        current = _parse(home, entries[index])
        windows = {k: v for k, v in current.context_windows.items() if k != model}
        if tokens is not None:
            windows[model] = tokens
        endpoint = current.model_copy(update={"context_windows": windows})
        merge(entries[index], _data(endpoint))
        _save(home, doc)
    return endpoint
