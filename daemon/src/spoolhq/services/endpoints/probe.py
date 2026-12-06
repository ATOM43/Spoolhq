"""Testing a custom endpoint with two probes, each reported on its own (T78):

- **Reachable**: ``GET <base_url>/models``. A server that lists no models still passes.
- **Calls tools**: one completion that declares a single trivial tool and requires it.
  A small model, or llama.cpp started without its chat template, answers in prose and
  never calls a tool; a run against it would fail in a way that is hard to read.

Paths are appended to ``base_url`` as given, as Codex does. The key never appears in a
result: every message passes through ``redact``.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from spoolhq.services.endpoints import EndpointFields, LastTest, ProbeResult

TIMEOUT_S = 3.0
MAX_MODELS = 200
EXCERPT = 200
TOOL_NAME = "spoolhq_ping"
PROMPT = f"Call the {TOOL_NAME} tool now."
NO_TOOLS = "This endpoint answers but cannot call tools, so a run would fail"
REDACTED = "[redacted]"
NO_RESPONSES_ROUTE = (
    "this server does not serve the responses route ({path}), which Codex needs; "
    "update it (older llama.cpp builds lack /v1/responses) or put a translating proxy in front"
)


def redact(text: str, key: str | None) -> str:
    return text.replace(key, REDACTED) if key else text


def _failure(exc: httpx.HTTPError) -> ProbeResult:
    if isinstance(exc, httpx.TimeoutException):
        return ProbeResult(passed=False, message=f"no answer within {TIMEOUT_S:g} s")
    return ProbeResult(passed=False, message="the endpoint did not answer")


def _excerpt(response: httpx.Response) -> str:
    text = " ".join(response.text.split())
    return f": {text[:EXCERPT]}" if text else ""


def reachable(client: httpx.Client, root: str) -> tuple[ProbeResult, list[str] | None]:
    try:
        response = client.get(f"{root}/models")
    except httpx.HTTPError as exc:
        return _failure(exc), None
    code = response.status_code
    if code in (401, 403):
        return ProbeResult(
            passed=False, message=f"the endpoint refused the key (HTTP {code})"
        ), None
    if code >= 500:
        return ProbeResult(passed=False, message=f"the endpoint answered HTTP {code}"), None
    if code != 200:
        return ProbeResult(
            passed=True, message=f"reachable; it lists no models (HTTP {code})"
        ), None
    try:
        names = [e["id"] for e in response.json()["data"] if isinstance(e, dict)]
    except (ValueError, KeyError, TypeError):
        return ProbeResult(passed=True, message="reachable; it lists no models"), None
    models = [n for n in names if isinstance(n, str) and 0 < len(n) <= 100][:MAX_MODELS]
    if not models:
        return ProbeResult(passed=True, message="reachable; it lists no models"), None
    return ProbeResult(passed=True, message=f"reachable; it lists {len(models)} models"), models


def _chat(model: str) -> dict[str, Any]:
    tool = {"name": TOOL_NAME, "description": "Answers pong.", "parameters": {"type": "object"}}
    return {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "tools": [{"type": "function", "function": tool}],
        "tool_choice": "required",
        "stream": False,
    }


def _responses(model: str) -> dict[str, Any]:
    tool = {"name": TOOL_NAME, "description": "Answers pong.", "parameters": {"type": "object"}}
    return {
        "model": model,
        "input": PROMPT,
        "tools": [{"type": "function", **tool}],
        "tool_choice": "required",
        "stream": False,
    }


def _chat_called(data: Any) -> bool:
    return bool(data["choices"][0]["message"].get("tool_calls"))


def _responses_called(data: Any) -> bool:
    return any(isinstance(i, dict) and i.get("type") == "function_call" for i in data["output"])


WIRE: dict[str, tuple[str, Callable[[str], dict[str, Any]], Callable[[Any], bool]]] = {
    "chat": ("chat/completions", _chat, _chat_called),
    "responses": ("responses", _responses, _responses_called),
}


def calls_tools(client: httpx.Client, root: str, wire_api: str, model: str | None) -> ProbeResult:
    if model is None:
        return ProbeResult(
            passed=False, message="no model to try: the endpoint lists none, so name one"
        )
    path, build, called = WIRE[wire_api]
    try:
        response = client.post(f"{root}/{path}", json=build(model))
    except httpx.HTTPError as exc:
        return _failure(exc)
    if response.status_code == 404 and wire_api == "responses":
        return ProbeResult(passed=False, message=NO_RESPONSES_ROUTE.format(path=f"/{path}"))
    if response.status_code != 200:
        message = f"the endpoint answered HTTP {response.status_code}{_excerpt(response)}"
        return ProbeResult(passed=False, message=message)
    try:
        ok = called(response.json())
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        ok = False
    if ok:
        return ProbeResult(passed=True, message=f"{model} called the test tool")
    return ProbeResult(passed=False, message=f"{NO_TOOLS}: {model} answered without calling it")


def probe_endpoint(
    fields: EndpointFields,
    key: str | None,
    model: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> LastTest:
    """Both probes, each with a ``TIMEOUT_S`` timeout; ``model`` defaults to the first
    listed one."""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    root = fields.base_url.rstrip("/")
    with httpx.Client(timeout=TIMEOUT_S, transport=transport, headers=headers) as client:
        found, models = reachable(client, root)
        tools = calls_tools(client, root, fields.wire_api, model or (models[0] if models else None))
    return LastTest(
        at=datetime.now(UTC),
        reachable=found.model_copy(update={"message": redact(found.message, key)}),
        calls_tools=tools.model_copy(update={"message": redact(tools.message, key)}),
        models=models,
    )
