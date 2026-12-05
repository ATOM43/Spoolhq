"""Model suggestions: live from a custom endpoint, else the shipped list (T82)."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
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


@pytest.fixture
def server() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Models)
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


@pytest.mark.parametrize("backend", ["codex-cli", "claude-code-cli", "claude-agent-sdk"])
def test_cli_backends_serve_the_shipped_list_without_the_network(
    backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_module(monkeypatch, suggestions, "httpx", Client=_no_network)
    found = suggestions.suggestions(backend, None)
    assert found.source == "shipped"
    assert found.models
    assert found.version


def test_the_shipped_list_is_versioned_and_lists_each_cli_backend() -> None:
    assert shipped("claude-code-cli").models[0].startswith("claude-")
    assert shipped("codex-cli").models[0].startswith("gpt-")
    unknown = shipped("other")
    assert unknown.models == () and unknown.reason


def test_every_shipped_model_records_how_it_was_verified() -> None:
    data = json.loads(
        files("spoolhq.services.agents").joinpath("catalog", "models.json").read_text("utf-8")
    )
    for backend, models in data["backends"].items():
        assert set(models) == set(data["provenance"][backend]), backend


def test_models_url_handles_both_url_styles() -> None:
    assert models_url("http://localhost:11434/v1/") == "http://localhost:11434/v1/models"
    assert models_url("http://localhost:4000") == "http://localhost:4000/v1/models"
