"""Model suggestions for one backend: live from a custom endpoint's models route, else the
list shipped with the app (``catalog/models.json``, versioned, updated with each release
through the update feed). Suggestions only: any valid model name may be configured (T82).
"""

import json
import threading
import time
from dataclasses import dataclass
from importlib.resources import files
from typing import Literal
from urllib.parse import urlsplit

import httpx

from spoolhq.services.agents.endpoint import LOCAL_HOSTS, endpoint_token

TIMEOUT_S = 3.0
CACHE_S = 30.0
MAX_MODELS = 200

Source = Literal["live", "shipped", "none"]


@dataclass(frozen=True)
class Suggestions:
    models: tuple[str, ...]
    source: Source
    version: str | None = None
    """The shipped list's version; None for a live list."""
    reason: str | None = None
    """Why the list is empty."""


_cache: dict[tuple[str, str], tuple[float, Suggestions]] = {}
_lock = threading.Lock()


def shipped(backend: str) -> Suggestions:
    data = json.loads(
        files("spoolhq.services.agents").joinpath("catalog", "models.json").read_text("utf-8")
    )
    models = tuple(data["backends"].get(backend, ()))
    reason = None if models else f"SpoolHQ ships no model list for {backend}"
    return Suggestions(models, "shipped" if models else "none", data["version"], reason)


def models_url(base_url: str) -> str:
    """``…/v1/models``: OpenAI-style URLs end in ``/v1``, Anthropic-style ones don't."""
    base = base_url.rstrip("/")
    return f"{base}/models" if base.endswith("/v1") else f"{base}/v1/models"


def live(backend: str, base_url: str, transport: httpx.BaseTransport | None = None) -> Suggestions:
    """The endpoint's models; an empty list with a reason when it can't be read."""
    parts = urlsplit(base_url)
    if parts.scheme not in {"http", "https"} or (
        parts.scheme == "http" and parts.hostname not in LOCAL_HOSTS
    ):
        return Suggestions((), "none", reason="plain http is allowed only for localhost; use https")
    key = (backend, base_url)
    with _lock:
        cached = _cache.get(key)
    if cached is not None and cached[0] > time.monotonic():
        return cached[1]
    token = endpoint_token(backend, base_url)
    headers = {} if token is None else {"Authorization": f"Bearer {token}", "x-api-key": token}
    try:
        with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
            response = client.get(models_url(base_url), headers=headers)
    except httpx.HTTPError:
        return Suggestions((), "none", reason="the endpoint did not answer")
    if response.status_code != httpx.codes.OK:
        return Suggestions((), "none", reason=f"the endpoint answered HTTP {response.status_code}")
    try:
        entries = response.json()["data"]
        names = [entry["id"] for entry in entries if isinstance(entry, dict)]
    except (ValueError, KeyError, TypeError):
        return Suggestions((), "none", reason="the endpoint's model list is not in a known format")
    models = tuple(name for name in names if isinstance(name, str) and 0 < len(name) <= 100)
    found = Suggestions(models[:MAX_MODELS], "live", reason=None if models else "it lists none")
    with _lock:
        _cache[key] = (time.monotonic() + CACHE_S, found)
    return found


def suggestions(
    backend: str, base_url: str | None, transport: httpx.BaseTransport | None = None
) -> Suggestions:
    """Live for a custom endpoint, else shipped; the shipped list makes no network call."""
    return shipped(backend) if base_url is None else live(backend, base_url, transport)
