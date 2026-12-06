"""The Reachable and Calls tools probes, against fake endpoints (T78)."""

import json

import httpx
import pytest

from spoolhq.services.endpoints import EndpointFields
from spoolhq.services.endpoints import probe as probe_module
from spoolhq.services.endpoints.probe import NO_TOOLS, REDACTED, TIMEOUT_S, probe_endpoint

KEY = "sk-probe-key-0123456789"  # noqa: S105 - a fake value the tests look for
LISTED = {"data": [{"id": "qwen3-coder"}, {"id": "llama-4"}]}
CHAT_TOOL_CALL = {
    "choices": [
        {"message": {"tool_calls": [{"type": "function", "function": {"name": "spoolhq_ping"}}]}}
    ]
}
CHAT_PROSE = {"choices": [{"message": {"content": "Sure! Pong."}}]}
RESPONSES_TOOL_CALL = {"output": [{"type": "function_call", "name": "spoolhq_ping"}]}


def endpoint(wire_api: str = "chat") -> EndpointFields:
    return EndpointFields(name="local", base_url="http://127.0.0.1:8080/v1/", wire_api=wire_api)


def fake(
    models: httpx.Response, completion: httpx.Response, seen: list[httpx.Request] | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return models if request.method == "GET" else completion

    return httpx.MockTransport(handler)


def test_a_listing_endpoint_that_calls_the_tool_passes_both() -> None:
    seen: list[httpx.Request] = []
    transport = fake(
        httpx.Response(200, json=LISTED), httpx.Response(200, json=CHAT_TOOL_CALL), seen
    )
    result = probe_endpoint(endpoint(), KEY, transport=transport)
    assert result.reachable.passed and result.calls_tools.passed
    assert result.models == ["qwen3-coder", "llama-4"]
    assert [str(r.url) for r in seen] == [
        "http://127.0.0.1:8080/v1/models",
        "http://127.0.0.1:8080/v1/chat/completions",
    ]
    assert all(r.headers["authorization"] == f"Bearer {KEY}" for r in seen)
    body = json.loads(seen[1].content)
    assert body["model"] == "qwen3-coder" and body["tool_choice"] == "required"
    assert [t["function"]["name"] for t in body["tools"]] == ["spoolhq_ping"]


@pytest.mark.parametrize("models", [httpx.Response(404), httpx.Response(200, json={"x": 1})])
def test_an_endpoint_that_lists_no_models_is_reachable_with_no_list(models: httpx.Response) -> None:
    transport = fake(models, httpx.Response(200, json=CHAT_TOOL_CALL))
    result = probe_endpoint(endpoint(), None, model="m", transport=transport)
    assert result.reachable.passed and result.models is None
    assert "lists no models" in result.reachable.message
    assert result.calls_tools.passed


def test_with_no_list_and_no_model_the_tool_probe_says_to_name_one() -> None:
    result = probe_endpoint(
        endpoint(), None, transport=fake(httpx.Response(404), httpx.Response(500))
    )
    assert not result.calls_tools.passed and "name one" in result.calls_tools.message


def test_a_responses_endpoint_returning_a_function_call_passes() -> None:
    seen: list[httpx.Request] = []
    transport = fake(
        httpx.Response(200, json=LISTED), httpx.Response(200, json=RESPONSES_TOOL_CALL), seen
    )
    result = probe_endpoint(endpoint("responses"), None, model="llama-4", transport=transport)
    assert result.calls_tools.passed
    assert str(seen[1].url) == "http://127.0.0.1:8080/v1/responses"
    body = json.loads(seen[1].content)
    assert (body["model"], body["tools"][0]["name"]) == ("llama-4", "spoolhq_ping")
    assert "authorization" not in seen[0].headers


@pytest.mark.parametrize(
    "answer", [httpx.Response(200, json=CHAT_PROSE), httpx.Response(200, text="not json")]
)
def test_prose_instead_of_a_tool_call_fails_saying_a_run_would_fail(answer: httpx.Response) -> None:
    result = probe_endpoint(
        endpoint(), None, transport=fake(httpx.Response(200, json=LISTED), answer)
    )
    assert result.reachable.passed and not result.calls_tools.passed
    assert result.calls_tools.message.startswith(NO_TOOLS)
    assert "cannot call tools, so a run would fail" in result.calls_tools.message


def test_a_silent_endpoint_fails_both_at_the_timeout_constant() -> None:
    assert TIMEOUT_S == 3.0
    timeouts: list[dict[str, float]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"])
        raise httpx.ReadTimeout("timed out", request=request)

    result = probe_endpoint(endpoint(), None, model="m", transport=httpx.MockTransport(handler))
    assert timeouts == [dict.fromkeys(("connect", "read", "write", "pool"), TIMEOUT_S)] * 2
    assert result.reachable.message == result.calls_tools.message == "no answer within 3 s"
    assert not result.reachable.passed and not result.calls_tools.passed


def test_a_refused_connection_and_server_errors_fail() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = probe_endpoint(endpoint(), None, model="m", transport=httpx.MockTransport(handler))
    assert result.reachable.message == "the endpoint did not answer"
    for code in (401, 500):
        failed = probe_endpoint(
            endpoint(), None, transport=fake(httpx.Response(code), httpx.Response(code))
        )
        assert not failed.reachable.passed and f"HTTP {code}" in failed.reachable.message


def test_a_failure_message_quoting_the_key_has_it_redacted() -> None:
    echo = httpx.Response(400, text=f"invalid api key {KEY} for model m")
    result = probe_endpoint(endpoint(), KEY, transport=fake(httpx.Response(200, json=LISTED), echo))
    assert not result.calls_tools.passed
    assert KEY not in result.model_dump_json()
    assert f"invalid api key {REDACTED}" in result.calls_tools.message


def test_redact_leaves_text_alone_without_a_key() -> None:
    assert probe_module.redact("text", None) == "text"


def test_a_404_on_the_responses_route_says_the_server_lacks_it() -> None:
    transport = fake(httpx.Response(200, json=LISTED), httpx.Response(404, text="Not Found"))
    result = probe_endpoint(endpoint("responses"), KEY, transport=transport)
    assert not result.calls_tools.passed
    assert result.calls_tools.message.startswith(
        "this server does not serve the responses route (/responses)"
    )
    assert "translating proxy" in result.calls_tools.message


def test_a_500_on_the_responses_route_is_still_the_generic_failure() -> None:
    transport = fake(httpx.Response(200, json=LISTED), httpx.Response(500, text="boom"))
    result = probe_endpoint(endpoint("responses"), KEY, transport=transport)
    assert result.calls_tools.message == "the endpoint answered HTTP 500: boom"
