"""Model suggestions: live from a custom endpoint, else the shipped list (T82)."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from socketserver import TCPServer
from typing import Any

import pytest

from spoolhq.services.agents import suggestions
from spoolhq.services.agents.suggestions import models_url, shipped
from tests.conftest import patch_module


class Models(BaseHTTPRequestHandler):
    paths: list[str] = []

    def do_GET(self) -> None:
        Models.paths.append(self.path)
        body = json.dumps({"data": [{"id": "llama4"}, {"id": "qwen4"}, {"id": "mistral-9"}]})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args: Any) -> None:
        pass


class Server(ThreadingHTTPServer):
    def server_bind(self) -> None:
        """Without HTTPServer's reverse DNS lookup, which takes 35 s on a macOS runner."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


@pytest.fixture
def server() -> Iterator[str]:
    httpd = Server(("127.0.0.1", 0), Models)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/v1"
    httpd.shutdown()
    httpd.server_close()


def test_a_custom_endpoint_lists_its_models_live(server: str) -> None:
    found = suggestions.suggestions("codex-cli", server)
    assert found.models == ("llama4", "qwen4", "mistral-9")
    assert found.source == "live"
    assert found.reason is None
    assert Models.paths[-1] == "/v1/models"


def test_a_dead_endpoint_is_an_empty_list_with_a_reason(free_port: int) -> None:
    found = suggestions.suggestions("codex-cli", f"http://127.0.0.1:{free_port}")
    assert found.models == ()
    assert found.source == "none"
    assert found.reason == "the endpoint did not answer"


def test_plain_http_to_another_host_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_module(monkeypatch, suggestions, "httpx", Client=_no_network)
    found = suggestions.suggestions("codex-cli", "http://models.example.com/v1")
    assert found.models == ()
    assert "only for localhost" in (found.reason or "")


def _no_network(*args: Any, **kwargs: Any) -> None:
    raise AssertionError("no outbound request may be attempted")


@pytest.mark.parametrize("backend", ["claude-code-cli", "claude-agent-sdk"])
def test_claude_backends_serve_the_shipped_list_without_the_network(
    backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_module(monkeypatch, suggestions, "httpx", Client=_no_network)
    found = suggestions.suggestions(backend, None)
    assert found.source == "shipped"
    assert found.models
    assert found.version


def test_the_shipped_list_is_versioned_and_lists_claude_but_not_codex() -> None:
    assert shipped("claude-code-cli").models[0].startswith("claude-")
    assert shipped("codex-cli").models == ()  # Codex lists its own, per account
    unknown = shipped("other")
    assert unknown.models == () and unknown.reason


@pytest.fixture
def codex_lists(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...] | None]:
    """What the fake ``codex debug models`` returns, one entry per call; calls counted."""
    answers: list[tuple[str, ...] | None] = []
    calls: list[None] = []

    def list_models() -> tuple[str, ...] | None:
        calls.append(None)
        return answers[len(calls) - 1]

    monkeypatch.setattr(suggestions, "_cache", {})
    monkeypatch.setitem(suggestions.QUERIED, "codex-cli", list_models)
    patch_module(monkeypatch, suggestions, "httpx", Client=_no_network)
    return answers


def test_codex_lists_its_accounts_models_live_and_caches_them(
    codex_lists: list[tuple[str, ...] | None],
) -> None:
    codex_lists.append(("gpt-6-luna", "gpt-5.6-luna"))
    found = suggestions.suggestions("codex-cli", None)
    assert (found.models, found.source, found.version) == (
        ("gpt-6-luna", "gpt-5.6-luna"),
        "live",
        None,
    )
    assert suggestions.suggestions("codex-cli", None) == found  # cached: Codex asked once


@pytest.mark.parametrize("answer", [None, ()], ids=["failed", "empty"])
def test_codex_that_cannot_list_falls_back_with_a_reason_and_is_asked_again(
    answer: tuple[str, ...] | None, codex_lists: list[tuple[str, ...] | None]
) -> None:
    codex_lists.extend([answer, ("gpt-6-luna",)])
    found = suggestions.suggestions("codex-cli", None)
    assert (found.models, found.source) == ((), "none")
    assert found.reason == "codex-cli did not list its models"
    assert suggestions.suggestions("codex-cli", None).models == ("gpt-6-luna",)


def test_a_failed_query_falls_back_to_a_shipped_list(
    monkeypatch: pytest.MonkeyPatch, codex_lists: list[tuple[str, ...] | None]
) -> None:
    monkeypatch.setitem(suggestions.QUERIED, "claude-code-cli", lambda: None)
    assert suggestions.suggestions("claude-code-cli", None) == shipped("claude-code-cli")


def test_a_custom_codex_endpoint_is_asked_not_the_cli(
    server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(suggestions.QUERIED, "codex-cli", _no_network)
    assert suggestions.suggestions("codex-cli", server).source == "live"


def test_every_shipped_model_records_how_it_was_verified() -> None:
    data = json.loads(
        files("spoolhq.services.agents").joinpath("catalog", "models.json").read_text("utf-8")
    )
    for backend, models in data["backends"].items():
        assert set(models) == set(data["provenance"][backend]), backend


def test_models_url_handles_both_url_styles() -> None:
    assert models_url("http://localhost:11434/v1/") == "http://localhost:11434/v1/models"
    assert models_url("http://localhost:4000") == "http://localhost:4000/v1/models"
