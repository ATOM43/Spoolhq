"""Daemon settings and write-only secrets (an in-memory keychain from the autouse
``keychain`` fixture)."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from spoolhq.core.config import DesktopSettings, load_settings
from tests.conftest import MemoryKeyring

SECRET = "sk-test-0123456789-do-not-leak"  # noqa: S105 - a fake value the test looks for


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_settings_show_where_secrets_come_from(
    client: TestClient, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SPOOLHQ_GITHUB_TOKEN", "from-env")
    body = client.get("/api/settings", headers=auth(token)).json()
    assert body["host"] == "127.0.0.1"
    assert "tauri://localhost" in body["allowed_origins"]
    assert body["secrets"] == {
        "anthropic": {"set": False, "source": None},
        "github": {"set": True, "source": "env"},
        "clickup": {"set": False, "source": None},
    }
    assert "from-env" not in str(body)


def test_a_secret_is_stored_and_never_echoed(
    client: TestClient,
    token: str,
    keychain: MemoryKeyring,
    home: Path,
    projects_dir: Path,
    workspace: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    responses = [
        client.put("/api/settings/secrets/clickup", json={"value": SECRET}, headers=auth(token)),
        client.get("/api/settings", headers=auth(token)),
    ]
    assert responses[0].status_code == 204
    assert responses[1].json()["secrets"]["clickup"] == {"set": True, "source": "keychain"}
    assert keychain.get_password("spoolhq", "clickup") == SECRET

    responses.append(client.delete("/api/settings/secrets/clickup", headers=auth(token)))
    assert responses[-1].status_code == 204
    assert keychain.get_password("spoolhq", "clickup") is None
    responses.append(client.delete("/api/settings/secrets/clickup", headers=auth(token)))
    assert responses[-1].status_code == 204

    assert all(SECRET not in r.text for r in responses)
    assert SECRET not in caplog.text
    for folder in (home, projects_dir):
        for path in folder.rglob("*"):
            if path.is_file():
                assert SECRET.encode() not in path.read_bytes(), path


def test_secret_refusals(client: TestClient, token: str) -> None:
    unknown = client.put("/api/settings/secrets/aws", json={"value": "x"}, headers=auth(token))
    assert (unknown.status_code, unknown.json()["error"]["field"]) == (422, "secret")
    empty = client.put("/api/settings/secrets/github", json={"value": ""}, headers=auth(token))
    assert empty.status_code == 422
    assert "value" not in empty.json()["error"]["message"].split(":", 1)[1]
    blank = client.put("/api/settings/secrets/github", json={"value": "  "}, headers=auth(token))
    assert (blank.status_code, blank.json()["error"]["field"]) == (422, "value")


def test_no_keychain_is_a_readable_error(
    client: TestClient, token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from keyring.errors import NoKeyringError

    def broken(*_args: object) -> None:
        raise NoKeyringError(SECRET)

    monkeypatch.setattr("keyring.set_password", broken)
    monkeypatch.setattr("keyring.delete_password", broken)
    put = client.put("/api/settings/secrets/github", json={"value": SECRET}, headers=auth(token))
    assert (put.status_code, put.json()["error"]["code"]) == (409, "keychain_unavailable")
    assert SECRET not in put.text
    delete = client.delete("/api/settings/secrets/github", headers=auth(token))
    assert delete.status_code == 409


def test_testing_a_secret_never_returns_or_logs_it(
    client: TestClient,
    token: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import functools

    import httpx

    from spoolhq.api.routers import settings as router
    from spoolhq.services.secrets.check import check_secret

    caplog.set_level(logging.DEBUG)
    statuses = iter([200, 401, 403, 500])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(statuses), text=SECRET, headers={"x-echo": SECRET})

    mocked = functools.partial(check_secret, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(router, "check_secret", mocked)
    url = "/api/settings/secrets/anthropic/test"

    unset = client.post(url, headers=auth(token))
    assert unset.json() == {"ok": False, "message": "Not set"}
    client.put("/api/settings/secrets/anthropic", json={"value": SECRET}, headers=auth(token))
    answers = [client.post(url, headers=auth(token)) for _ in range(4)]
    assert [a.json() for a in answers] == [
        {"ok": True, "message": "Key works"},
        {"ok": False, "message": "Rejected (401)"},
        {"ok": False, "message": "Rejected (403)"},
        {"ok": False, "message": "Unexpected response (500)"},
    ]
    for response in [unset, *answers]:
        assert SECRET not in response.text
        assert SECRET not in str(response.headers)
    assert SECRET not in caplog.text
    assert all(SECRET not in str(r.__dict__) for r in caplog.records)


def test_testing_a_secret_needs_the_token_and_a_known_name(client: TestClient, token: str) -> None:
    assert client.post("/api/settings/secrets/github/test").status_code == 401
    unknown = client.post("/api/settings/secrets/aws/test", headers=auth(token))
    assert (unknown.status_code, unknown.json()["error"]["field"]) == (422, "secret")


def test_keep_running_defaults_on_and_is_saved_to_config_toml(
    client: TestClient, token: str, home: Path
) -> None:
    assert client.get("/api/settings", headers=auth(token)).json()["desktop"] == {
        "keep_running": True,
        "check_updates": True,
    }
    (home / "config.toml").write_text('# mine\nlog_level = "info"\n', encoding="utf-8")

    put = client.put("/api/settings/desktop", json={"keep_running": False}, headers=auth(token))

    assert put.status_code == 200
    assert put.json() == {"keep_running": False, "check_updates": True}
    assert (home / "config.toml").read_text(encoding="utf-8") == (
        '# mine\nlog_level = "info"\n\n[desktop]\nkeep_running = false\n'
    )
    body = client.get("/api/settings", headers=auth(token)).json()
    assert body["desktop"] == {"keep_running": False, "check_updates": True}


def test_check_updates_is_saved_alone_and_keeps_keep_running(
    client: TestClient, token: str, home: Path
) -> None:
    (home / "config.toml").write_text("[desktop]\nkeep_running = false\n", encoding="utf-8")
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"desktop": DesktopSettings(keep_running=False)}
    )

    put = client.put("/api/settings/desktop", json={"check_updates": False}, headers=auth(token))

    assert put.json() == {"keep_running": False, "check_updates": False}
    assert (home / "config.toml").read_text(encoding="utf-8") == (
        "[desktop]\ncheck_updates = false\nkeep_running = false\n"
    )
    assert (
        client.put(
            "/api/settings/desktop", json={"check_updates": "maybe"}, headers=auth(token)
        ).status_code
        == 422
    )


def test_keep_running_needs_the_token_and_a_bool(client: TestClient, token: str) -> None:
    url = "/api/settings/desktop"
    assert client.put(url, json={"keep_running": False}).status_code == 401
    assert client.put(url, json={"keep_running": "maybe"}, headers=auth(token)).status_code == 422


def test_a_config_toml_that_cannot_be_edited_is_left_alone(
    client: TestClient, token: str, home: Path
) -> None:
    (home / "config.toml").write_text("desktop.keep_running = true\n", encoding="utf-8")
    put = client.put("/api/settings/desktop", json={"keep_running": False}, headers=auth(token))
    assert put.status_code == 409
    assert put.json()["error"]["code"] == "config_not_saved"
    assert (home / "config.toml").read_text(encoding="utf-8") == "desktop.keep_running = true\n"


def test_the_agent_defaults_are_saved_and_the_rest_stays(
    client: TestClient, token: str, home: Path
) -> None:
    url, none = "/api/settings/agents", {"default_backend": None, "default_model": None}
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth(token)).json() == none
    (home / "config.toml").write_text("# mine\nport = 9000  # why\n", encoding="utf-8")
    body = {"default_backend": "codex-cli", "default_model": "gpt-x"}
    assert client.put(url, json=body, headers=auth(token)).json() == body
    assert client.get(url, headers=auth(token)).json() == body
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert text.startswith("# mine\nport = 9000  # why\n")
    assert load_settings().agents.model_dump() == body
    assert client.put(url, json=none, headers=auth(token)).json() == none
    assert load_settings().agents.model_dump() == none


@pytest.mark.parametrize(
    "body", [{"default_backend": "nope"}, {"default_model": "--flag"}, {"api_key": "x"}]
)
def test_bad_agent_defaults_are_refused(
    client: TestClient, token: str, home: Path, body: dict[str, str]
) -> None:
    put = client.put("/api/settings/agents", json=body, headers=auth(token))
    assert put.status_code == 422
    assert not (home / "config.toml").exists() or "agents" not in (home / "config.toml").read_text()
