"""The reference images in the API: one commit per change, nothing written when refused, and
the larger body on the image route only (T107)."""

import base64
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import anyio
import pytest
from fastapi.testclient import TestClient
from httpx import Response

from spoolhq.api import create_app
from spoolhq.core.config import load_settings
from spoolhq.services.agents.images import MAX_IMAGE_BYTES, MAX_IMAGES
from spoolhq.services.git import BranchMovedError
from spoolhq.services.planner import ui_images
from spoolhq.services.planner.ui_images import ABOUT_FILE
from tests.conftest import PNG, REFERENCES, commit_file, run_git

BASE = "/api/projects/demo/ui-references"
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 24
MIB = 1024 * 1024


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class Images:
    def __init__(self, client: TestClient, repo: Path, workspace: Path) -> None:
        self.client, self.repo, self.workspace = client, repo, workspace
        self.folder = repo / REFERENCES

    def put(self, name: str, data: bytes = PNG, **more: Any) -> Response:
        body = {"content": b64(data), **more}
        return self.client.put(f"{BASE}/{quote(name, safe='')}", json=body)

    def listing(self) -> dict[str, Any]:
        response = self.client.get(BASE)
        assert response.status_code == 200
        found: dict[str, Any] = response.json()
        return found

    def names(self) -> list[str]:
        return [image["name"] for image in self.listing()["images"]]

    def log(self) -> list[str]:
        return run_git(self.repo, "log", "--format=%s", "main").splitlines()

    def status(self) -> str:
        return run_git(self.repo, "status", "--porcelain")


@pytest.fixture
def images(ui_project: Path, git_repo: Path, git_identity: None, token: str) -> Iterator[Images]:
    settings = load_settings()
    app = create_app(settings, token=token)
    headers = {"Authorization": f"Bearer {token}"}
    url = f"http://127.0.0.1:{settings.port}"
    with TestClient(app, base_url=url, headers=headers) as client:
        yield Images(client, git_repo, ui_project)


def refused(images: Images, response: Response, status: int, text: str) -> None:
    assert response.status_code == status, response.text
    assert text in response.json()["error"]["message"]
    assert images.log() == ["initial commit"] and not (images.workspace / ABOUT_FILE).exists()


def test_adding_one_is_one_commit_and_leaves_the_checkout_clean(images: Images) -> None:
    assert images.listing() == {"enabled": True, "folder": REFERENCES, "images": [], "skipped": []}
    added = images.put("Home page.png", note=" The\nhome  page ", view="current")
    assert added.status_code == 200
    [image] = added.json()["images"]
    assert image == {
        "name": "Home page.png",
        "size": len(PNG),
        "committed": True,
        "note": "The home page",
        "view": "current",
        "problem": None,
    }
    assert added.json() == images.listing()
    assert images.log()[0] == "docs: add UI reference Home page.png"
    changed = run_git(images.repo, "show", "--format=", "--name-only", "main").strip()
    assert changed == f"{REFERENCES}/Home page.png"
    assert (images.folder / "Home page.png").read_bytes() == PNG and images.status() == ""
    # The app's bridge can send neither PATCH nor an encoded path.
    query = f"{BASE}?file_name=b.JPG"
    assert images.client.put(query, json={"content": b64(JPEG)}).status_code == 200
    images.client.post(query, json={"view": "target"})
    assert images.listing()["images"][1]["view"] == "target"
    assert images.client.delete(query).status_code == 200
    assert images.names() == ["Home page.png"]


@pytest.mark.parametrize(
    ("name", "data", "text"),
    [
        ("../a.png", PNG, "file name"),
        ("a/b.png", PNG, "file name"),
        (".a.png", PNG, "file name"),
        ("a.gif", PNG, "file name"),
        ("a;.png", PNG, "file name"),
        ("a" * 97 + ".png", PNG, "file name"),
        ("a.png", JPEG, "not a PNG"),
        ("a.jpeg", PNG, "not a JPEG"),
        ("a.png", b"text", "not a PNG"),
        ("a.png", b"", "not a PNG"),
        ("a.png", PNG + b"\0" * (MAX_IMAGE_BYTES + 1 - len(PNG)), "over 5 MB"),
    ],
    ids=range(11),
)
def test_a_wrong_name_or_content_is_refused(
    images: Images, name: str, data: bytes, text: str
) -> None:
    refused(images, images.put(name, data), 422, text)
    assert not images.folder.exists() and not list(images.repo.glob("**/*.png"))


def test_other_wrong_requests_are_refused(images: Images) -> None:
    url = f"{BASE}/a.png"
    refused(images, images.client.put(url, json={"content": "%%%"}), 422, "base64")
    refused(images, images.put("a.png", note="x" * 201), 422, "at most 200")
    refused(images, images.put("a.png", view="later"), 422, "current")
    (images.repo / "mine.txt").write_text("x", encoding="utf-8")
    refused(images, images.put("a.png"), 409, "uncommitted changes")
    (images.repo / "mine.txt").unlink()
    run_git(images.repo, "switch", "--quiet", "-c", "other")
    refused(images, images.put("a.png"), 409, "main is not checked out")


def test_the_largest_image_fits(images: Images) -> None:
    largest = PNG + b"\0" * (MAX_IMAGE_BYTES - len(PNG))
    assert images.put("a.png", largest).json()["images"][0]["size"] == MAX_IMAGE_BYTES


def test_a_linked_folder_is_refused(images: Images, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (images.repo / "docs").symlink_to(outside, target_is_directory=True)
    run_git(images.repo, "add", "docs")
    run_git(images.repo, "commit", "--quiet", "--amend", "--allow-empty", "-m", "initial commit")
    refused(images, images.put("a.png"), 409, "docs is a symlink")
    assert list(outside.iterdir()) == []


def test_the_twenty_first_image_is_refused(images: Images) -> None:
    images.folder.mkdir(parents=True)
    for n in range(MAX_IMAGES):
        (images.folder / f"{n}.png").write_bytes(PNG)
    run_git(images.repo, "add", ".")
    run_git(images.repo, "commit", "--quiet", "--amend", "--allow-empty", "-m", "initial commit")
    refused(images, images.put("a.png"), 409, "at most 20")
    assert images.put("0.png", PNG + b"\0", replace=True).status_code == 200


def test_an_existing_name_needs_replace(images: Images) -> None:
    images.put("a.png", note="Old")
    again = images.put("a.png", PNG + b"\0")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_exists")
    other = images.put("A.PNG", replace=True)
    assert other.status_code == 409 and "differs only in case" in other.json()["error"]["message"]
    assert (images.folder / "a.png").read_bytes() == PNG and len(images.log()) == 2
    replaced = images.put("a.png", PNG + b"\0", replace=True, view="target").json()["images"]
    assert [(i["note"], i["view"], i["size"]) for i in replaced] == [("Old", "target", 33)]


def test_a_branch_that_moves_is_tried_again_three_times(
    images: Images, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, moves = ui_images.commit_files, [1]

    def moving(repo: Path, branch: str, files: Any, message: str, *, base: str | None) -> Any:
        if moves:
            commit_file(images.repo, f"t{moves.pop()}.txt", "x", "T01: merged")
        return real(repo, branch, files, message, base=base)

    monkeypatch.setattr(ui_images, "commit_files", moving)
    assert images.put("a.png").status_code == 200
    assert images.log()[:2] == ["docs: add UI reference a.png", "T01: merged"]
    tries = []

    def never(*args: Any, **kwargs: Any) -> None:
        tries.append(1)
        raise BranchMovedError("moved")

    monkeypatch.setattr(ui_images, "commit_files", never)
    response = images.put("b.png")
    assert response.status_code == 409 and "moved 3 times" in response.json()["error"]["message"]
    assert len(tries) == 3 and images.names() == ["a.png"]


def test_removing_a_committed_and_an_uncommitted_image(images: Images) -> None:
    images.put("a.png", note="Old")
    (images.folder / "loose (1).png").write_bytes(PNG)
    assert [i["committed"] for i in images.listing()["images"]] == [True, False]
    assert images.client.delete(f"{BASE}/a.png").status_code == 409  # the loose one is a change
    count = len(images.log())
    assert images.client.delete(f"{BASE}/loose%20%281%29.png").status_code == 200
    assert images.names() == ["a.png"] and len(images.log()) == count and images.status() == ""

    assert images.client.delete(f"{BASE}/a.png").json()["images"] == []
    assert images.log()[0] == "docs: remove UI reference a.png" and images.status() == ""
    assert json.loads((images.workspace / ABOUT_FILE).read_text("utf-8")) == {}
    for name in ("a.png", "..%2F..%2F..%2FREADME.md"):
        assert images.client.delete(f"{BASE}/{name}").status_code == 404


def test_the_list_names_what_the_design_run_skips_or_refuses(images: Images) -> None:
    (images.folder / "sub").mkdir(parents=True)
    (images.folder / "sub" / "deep.png").write_bytes(PNG)
    (images.folder / "text.png").write_text("x", encoding="utf-8")
    (images.folder / "notes.md").write_text("x", encoding="utf-8")
    found = images.listing()
    assert [(i["name"], i["problem"]) for i in found["images"]] == [
        ("sub/deep.png", None),
        ("text.png", "not a PNG or JPEG"),
    ]
    assert found["skipped"] == [{"name": "notes.md", "reason": "not a PNG or JPEG"}]


def test_describing_one_makes_no_commit(images: Images) -> None:
    images.put("a.png")
    url, count = f"{BASE}/a.png", len(images.log())
    images.client.patch(url, json={"note": "Parts", "view": "current"})
    assert images.client.patch(url, json={"note": None}).json()["images"][0]["view"] == "current"
    assert images.listing()["images"][0]["note"] is None
    assert images.client.patch(url, json={"note": "x" * 201}).status_code == 422
    lone = images.client.patch(url, content=b'{"note": "\\ud800"}')
    assert lone.status_code == 422
    assert images.client.patch(f"{BASE}/b.png", json={"note": "x"}).status_code == 404
    assert len(images.log()) == count and images.status() == ""
    (images.workspace / ABOUT_FILE).write_text('{"a.png": {"view": 3}, "b": 1}', "utf-8")
    assert images.listing()["images"][0]["view"] is None


def test_only_the_image_route_takes_a_larger_body(images: Images) -> None:
    body = b'{"content": "' + b"A" * (6 * MIB) + b'"}'
    headers = {"Content-Type": "application/json"}
    client = images.client
    for url in (f"{BASE}/a.png", f"{BASE}?file_name=a.png"):
        passed = client.put(url, content=body, headers=headers)
        assert passed.status_code == 422 and "not a PNG" in passed.text
        assert client.put(url, content=b" " * (7 * MIB + 1), headers=headers).status_code == 413
    for method, path in [
        ("PATCH", f"{BASE}/a.png"),
        ("POST", BASE),
        ("DELETE", f"{BASE}/a.png"),
        ("PUT", "/api/projects/demo/spec"),
        ("PUT", "/api/projects/demo/plan/ui-spec/text"),
        ("PUT", "/api/projects/demo/spec/ui-references"),
    ]:
        response = client.request(method, path, content=body, headers=headers)
        assert response.status_code == 413, path


def test_without_a_token_the_body_is_never_read() -> None:
    from spoolhq.api.security import LocalOnlyMiddleware

    sent = []

    async def never(*args: Any) -> Any:
        raise AssertionError("read or passed on")

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "PUT",
        "path": f"{BASE}/a.png",
        "headers": [(b"host", b"127.0.0.1:1")],
    }
    app = LocalOnlyMiddleware(never, port=1, token="t")  # noqa: S106 - not a secret
    anyio.run(app, scope, never, send)
    assert sent[0]["status"] == 401
