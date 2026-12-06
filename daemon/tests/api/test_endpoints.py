"""`/api/settings/endpoints`: custom endpoints in application settings (T78)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from spoolhq.api.routers import endpoints as endpoints_router
from spoolhq.services.endpoints import EndpointFields, LastTest, ProbeResult, endpoints_path
from spoolhq.services.secrets import read_endpoint_key

KEY = "sk-api-endpoint-key-0123456789"  # noqa: S105 - a fake value the tests look for
URL = "/api/settings/endpoints"
LOCAL = {"name": "local", "base_url": "http://127.0.0.1:8080/v1", "label": "Llama"}


def _files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_add_list_edit_delete(client: TestClient, auth: dict[str, str], home: Path) -> None:
    assert client.get(URL, headers=auth).json() == []
    created = client.post(URL, json={**LOCAL, "key": KEY}, headers=auth)
    assert created.status_code == 201
    assert created.json() == {
        **LOCAL,
        "wire_api": "responses",
        "key_set": True,
        "last_test": None,
        "context_windows": {},
    }
    assert KEY not in created.text and KEY not in client.get(URL, headers=auth).text
    assert KEY not in endpoints_path(home).read_text(encoding="utf-8")
    edited = client.put(f"{URL}/local", json={**LOCAL, "wire_api": "chat"}, headers=auth)
    assert edited.json()["wire_api"] == "chat" and edited.json()["key_set"] is True
    assert client.delete(f"{URL}/local", headers=auth).status_code == 204
    assert client.get(URL, headers=auth).json() == []
    assert read_endpoint_key("local") is None


def test_nothing_is_written_into_a_project(
    run_client: TestClient, auth: dict[str, str], run_project: Path
) -> None:
    before = _files(run_project)
    assert run_client.post(URL, json={**LOCAL, "key": KEY}, headers=auth).status_code == 201
    assert run_client.put(f"{URL}/local", json=LOCAL, headers=auth).status_code == 200
    assert _files(run_project) == before


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({**LOCAL, "base_url": "http://api.example.com/v1"}, "base_url"),
        ({**LOCAL, "name": "My.Endpoint"}, "name"),
        ({**LOCAL, "wire_api": "grpc"}, "wire_api"),
    ],
)
def test_invalid_fields_are_422_naming_the_field(
    client: TestClient, auth: dict[str, str], body: dict[str, str], field: str
) -> None:
    response = client.post(URL, json=body, headers=auth)
    assert response.status_code == 422
    assert response.json()["error"]["field"] == field


def test_a_duplicate_name_a_rename_and_a_missing_endpoint_are_refused(
    client: TestClient, auth: dict[str, str]
) -> None:
    client.post(URL, json=LOCAL, headers=auth)
    duplicate = client.post(URL, json=LOCAL, headers=auth)
    assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "endpoint_exists")
    renamed = client.put(f"{URL}/local", json={**LOCAL, "name": "other"}, headers=auth)
    assert renamed.status_code == 422
    missing = {**LOCAL, "name": "nope"}
    assert client.put(f"{URL}/nope", json=missing, headers=auth).status_code == 404
    assert client.delete(f"{URL}/nope", headers=auth).status_code == 404


def test_a_broken_file_is_409(client: TestClient, auth: dict[str, str], home: Path) -> None:
    home.mkdir(exist_ok=True)
    endpoints_path(home).write_text("endpoints: [", encoding="utf-8")
    response = client.get(URL, headers=auth)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "config_not_saved")


def test_test_uses_the_stored_key_and_keeps_the_result(
    client: TestClient, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, str | None, str | None]] = []

    def fake_probe(fields: EndpointFields, key: str | None, model: str | None) -> LastTest:
        seen.append((fields.base_url, key, model))
        return LastTest(
            at=datetime(2026, 12, 6, tzinfo=UTC),
            reachable=ProbeResult(passed=True, message="reachable"),
            calls_tools=ProbeResult(passed=False, message="cannot call tools"),
            models=["m"],
        )

    monkeypatch.setattr(endpoints_router, "probe_endpoint", fake_probe)
    client.post(URL, json={**LOCAL, "key": KEY}, headers=auth)
    response = client.post(f"{URL}/test", json=LOCAL, headers=auth)
    assert response.json()["calls_tools"] == {"passed": False, "message": "cannot call tools"}
    assert KEY not in response.text
    assert seen == [(LOCAL["base_url"], KEY, None)]
    listed = client.get(URL, headers=auth).json()[0]
    assert listed["last_test"]["models"] == ["m"]
    # An unsaved form's own key is used, and its result isn't kept on any endpoint.
    form = {"name": "new", "base_url": "https://h.example.com/v1", "key": "typed", "model": "x"}
    client.post(f"{URL}/test", json=form, headers=auth)
    assert seen[-1] == ("https://h.example.com/v1", "typed", "x")
    assert [e["name"] for e in client.get(URL, headers=auth).json()] == ["local"]


def test_the_routes_need_the_token(client: TestClient) -> None:
    assert client.get(URL).status_code == 401


def test_a_models_context_window_is_set_and_cleared_on_this_machine(
    run_client: TestClient, auth: dict[str, str], run_project: Path
) -> None:
    before = _files(run_project)
    assert run_client.post(URL, json={**LOCAL, "key": KEY}, headers=auth).status_code == 201
    route = f"{URL}/local/context-window"
    body = {"model": "qwythos-coder", "context_window": 24576}
    assert run_client.put(route, json=body, headers=auth).json()["context_windows"] == {
        "qwythos-coder": 24576
    }
    cleared = run_client.put(route, json={"model": "qwythos-coder"}, headers=auth)
    assert cleared.json()["context_windows"] == {}
    assert (
        run_client.put(route, json={**body, "context_window": 0}, headers=auth).status_code == 422
    )
    assert run_client.put(f"{URL}/gone/context-window", json=body, headers=auth).status_code == 404
    assert _files(run_project) == before
