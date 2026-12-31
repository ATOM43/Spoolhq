"""Is it an outage? One request without a login, asked of the host that didn't answer (T158)."""

import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from spoolhq.services.agents import AgentRunner, ClaudeCliRunner, CodexCliRunner, FakeRunner
from spoolhq.services.git import GitError, RemoteError
from spoolhq.services.runloop import outage
from tests.conftest import GITHUB_URL, Network

GITHUB_QUESTION = f"{GITHUB_URL}.git/info/refs?service=git-upload-pack"


@pytest.mark.parametrize(
    ("status", "away"),
    [
        (200, False),
        (401, False),
        (404, False),
        (301, False),
        (429, True),
        (500, True),
        (503, True),
    ],
)
def test_an_answer_says_whether_it_was_an_outage(network: Network, status: int, away: bool) -> None:
    network.status = status
    assert outage.unreachable(GITHUB_QUESTION) is away
    assert [str(request.url) for request in network.asked] == [GITHUB_QUESTION]


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("no route to host"),
        httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]"),
        httpx.ReadTimeout("timed out"),
        httpx.RemoteProtocolError("closed"),
    ],
)
def test_no_answer_is_an_outage(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        raise error

    monkeypatch.setattr(outage, "transport", httpx.MockTransport(fail))
    assert outage.unreachable(GITHUB_QUESTION)


def test_a_question_that_hangs_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    """As a name lookup does, which httpx's own timeout leaves out."""

    def hang(_request: httpx.Request) -> httpx.Response:
        time.sleep(0.5)
        return httpx.Response(200)

    monkeypatch.setattr(outage, "transport", httpx.MockTransport(hang))
    monkeypatch.setattr(outage, "ANSWER_S", 0.05)
    assert outage.unreachable(GITHUB_QUESTION)


def test_what_cannot_be_asked_is_no_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_request: httpx.Request) -> httpx.Response:
        raise ImportError("socksio")

    monkeypatch.setattr(outage, "transport", httpx.MockTransport(broken))
    assert not outage.unreachable(GITHUB_QUESTION)


def test_the_question_carries_no_login(
    network: Network, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    netrc = tmp_path / ".netrc"
    netrc.write_text("default login me password secret\n", encoding="utf-8", newline="\n")
    netrc.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("HOME", str(tmp_path))
    runner = ClaudeCliRunner(base_url="https://me:secret@model.example:8443/v1?key=secret")
    outage.unreachable(GITHUB_QUESTION)
    network.away = True
    lost = outage.provider_lost(runner, "it failed")
    assert lost is not None and (lost.host, lost.error) == ("model.example", "it failed")
    assert str(network.asked[1].url) == "https://model.example:8443/"
    for request in network.asked:
        assert request.method == "GET"
        assert not {"authorization", "cookie"} & {name.lower() for name in request.headers}
        assert "secret" not in f"{request.url}{request.headers}"


@pytest.mark.parametrize(
    ("runner", "host"),
    [
        (ClaudeCliRunner(), "api.anthropic.com"),
        (ClaudeCliRunner(base_url="http://127.0.0.1:8080"), None),
        (CodexCliRunner(base_url="http://localhost:11434/v1"), None),
        (CodexCliRunner(base_url="http://[::1]:11434/v1"), None),
        (FakeRunner([]), None),
    ],
)
def test_a_server_on_this_machine_is_never_asked(
    network: Network, runner: AgentRunner, host: str | None
) -> None:
    network.away = True
    lost = outage.provider_lost(runner, "it failed")
    assert (lost.host if lost else None) == host
    assert [request.url.host for request in network.asked] == ([host] if host else [])


def failing(*errors: GitError | None) -> Callable[[], str]:
    left = list(errors)

    def call() -> str:
        if (error := left.pop(0)) is not None:
            raise error
        return "done"

    return call


def test_a_failed_command_is_tried_once_more_when_github_answers(network: Network) -> None:
    lost, refused = RemoteError("no network"), RemoteError("no permission")
    assert outage.reach(GITHUB_URL, failing(lost, None)) == "done"
    with pytest.raises(RemoteError, match="no permission"):
        outage.reach(GITHUB_URL, failing(lost, refused, None))
    assert len(network.asked) == 2
    network.away = True
    with pytest.raises(outage.OutageError) as away:
        outage.reach("git@github.com:acme/demo.git", failing(lost, None))
    assert str(away.value) == (
        "github.com can't be reached now. Check the connection and start again"
    )
    assert away.value.error == "no network"
    assert str(network.asked[-1].url) == GITHUB_QUESTION


def test_a_refusal_is_never_asked_about(network: Network) -> None:
    with pytest.raises(GitError, match="protected"):
        outage.reach(GITHUB_URL, failing(GitError("protected")))
    assert network.asked == []
