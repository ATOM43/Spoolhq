"""Getting the program: a local server stands in for GitHub."""

import errno
import hashlib
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from spoolhq.services.codegraph import download, program
from spoolhq.services.codegraph.download import ready_program
from spoolhq.services.codegraph.errors import NoCodeMap, Stopped
from spoolhq.services.codegraph.program import Asset, Program, Release, programs, remove_older
from tests.conftest import patch_module

BODY = b"the program's bytes" * 1000
Answer = Callable[[BaseHTTPRequestHandler], None]


def never() -> bool:
    return False


def serve(body: bytes, length: int | None = None) -> Answer:
    def answer(request: BaseHTTPRequestHandler) -> None:
        request.send_response(200)
        if length is not None:
            request.send_header("Content-Length", str(length))
        request.end_headers()
        request.wfile.write(body)

    return answer


def redirect(to: str) -> Answer:
    def answer(request: BaseHTTPRequestHandler) -> None:
        request.send_response(302)
        request.send_header("Location", to)
        request.end_headers()

    return answer


def dripping(request: BaseHTTPRequestHandler) -> None:
    request.send_response(200)
    request.end_headers()
    for _ in range(600):
        request.wfile.write(b"x")
        time.sleep(0.05)


class GitHub:
    """``answer`` for each request; every request's host and path in ``asked``."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.asked: list[str] = []
        self.answer: Answer = serve(BODY)

    def client(self) -> httpx.Client:
        inner, port = httpx.HTTPTransport(), self.port

        class Local(httpx.BaseTransport):
            def handle_request(self, request: httpx.Request) -> httpx.Response:
                url = request.url.copy_with(scheme="http", host="127.0.0.1", port=port)
                headers = {**request.headers, "X-Asked": str(request.url)}
                return inner.handle_request(httpx.Request(request.method, url, headers=headers))

        return httpx.Client(transport=Local(), timeout=5, follow_redirects=False)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Iterator[GitHub]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            found.asked.append(self.headers["X-Asked"])
            try:
                found.answer(self)
            except OSError:
                pass  # SpoolHQ hung up

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    found = GitHub(server.server_address[1])
    monkeypatch.setattr(download, "_client", found.client)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield found
    server.shutdown()
    server.server_close()


def release(version: str = "1.2.3", body: bytes = BODY) -> Release:
    asset = Asset("graphify-test", len(body), hashlib.sha256(body).hexdigest())
    return Release(version, 1, {program.system(): asset})


@pytest.fixture(autouse=True)
def newest(monkeypatch: pytest.MonkeyPatch) -> Release:
    found = release()
    monkeypatch.setattr(program, "RELEASES", (found,))
    return found


def put(home: Path, found: Release, body: bytes = BODY) -> Program:
    """``found`` as if it had been downloaded before."""
    path = home / "tools" / "graphify" / found.id / "graphify-test"
    path.parent.mkdir(parents=True)
    path.write_bytes(body)
    return next(p for p in programs(home) if p.release is found)


def files(home: Path) -> list[str]:
    root = home / "tools" / "graphify"
    return sorted(p.name for p in root.rglob("*") if p.is_file() and p.name != "lock")


def test_the_first_use_fetches_it_and_the_second_does_not(github: GitHub, home: Path) -> None:
    lines: list[str] = []
    found = ready_program(home, lines.append, never)
    assert found.path == home / "tools" / "graphify" / "1.2.3-1" / "graphify-test"
    assert found.path.read_bytes() == BODY
    assert lines == ["getting Graphify 1.2.3 (0 MB), once"]
    address = "https://github.com/ATOM43/Spoolhq/releases/download/graphify-1.2.3-1/graphify-test"
    assert github.asked == [address]

    assert ready_program(home, lines.append, never) == found
    assert len(github.asked) == len(lines) == 1
    assert files(home) == ["graphify-test"]


def test_only_the_user_can_read_or_start_it(github: GitHub, home: Path) -> None:
    path = ready_program(home, print, never).path
    if program.system()[0] != "win32":
        assert path.stat().st_mode & 0o777 == 0o700
        assert path.parent.stat().st_mode & 0o777 == 0o700


def test_githubs_own_file_server_is_followed(github: GitHub, home: Path) -> None:
    to = "https://release-assets.githubusercontent.com/x?sig=1"

    def answer(request: BaseHTTPRequestHandler) -> None:
        (serve(BODY) if request.path.startswith("/x") else redirect(to))(request)

    github.answer = answer
    assert ready_program(home, print, never).intact()
    assert github.asked[1] == to


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (serve(b"y" * len(BODY)), "its SHA-256 is wrong"),
        (serve(BODY + b"more"), f"more than the expected {len(BODY)} bytes came"),
        (serve(BODY[:-1]), f"{len(BODY) - 1} of {len(BODY)} bytes came"),
        (serve(BODY[:-1], len(BODY)), "peer closed connection"),
        (lambda request: request.send_error(404), "GitHub answered 404"),
        (lambda request: request.connection.close(), ""),
        (redirect("https://example.com/x"), "refused an address that isn't GitHub's: example.com"),
        (redirect("https://github.com.example.com/x"), "refused an address"),
        (redirect("https://evilgithubusercontent.com/x"), "refused an address"),
        (redirect("http://github.com/x"), "refused an address"),
        (redirect("https://github.com:444/x"), "refused an address"),
        (redirect("https://me@github.com/x"), "refused an address"),
        (redirect("https://github.com/again"), "too many redirects"),
    ],
)
def test_anything_else_is_refused_and_leaves_nothing(
    github: GitHub, home: Path, answer: Answer, reason: str
) -> None:
    github.answer = answer
    with pytest.raises(NoCodeMap) as raised:
        ready_program(home, print, never)
    assert str(raised.value).startswith("Graphify couldn't be downloaded (")
    assert reason in str(raised.value)
    assert files(home) == []
    assert len(github.asked) == (6 if "too many" in reason else 1)  # no second try

    github.answer = serve(BODY)  # the next run tries again
    assert ready_program(home, print, never).intact()


def test_a_slow_server_is_given_up(
    github: GitHub, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(download, "TOTAL_S", 0.3)
    github.answer = dripping
    with pytest.raises(NoCodeMap, match="it took more than"):
        ready_program(home, print, never)
    assert files(home) == []


def test_a_full_disk(github: GitHub, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_: object) -> int:
        raise OSError(errno.ENOSPC, "No space left on device", "/some/path")

    patch_module(monkeypatch, download, "os", open=full)
    with pytest.raises(NoCodeMap, match=r"\(No space left on device\)$"):
        ready_program(home, print, never)


def test_a_folder_that_cannot_be_written(github: GitHub, home: Path) -> None:
    home.mkdir(exist_ok=True)
    (home / "tools").write_text("a file", encoding="utf-8")
    with pytest.raises(NoCodeMap, match="couldn't be downloaded"):
        ready_program(home, print, never)
    assert github.asked == []


def test_two_projects_at_once_download_once(github: GitHub, home: Path) -> None:
    def slowly(request: BaseHTTPRequestHandler) -> None:
        time.sleep(0.5)
        serve(BODY)(request)

    github.answer = slowly
    found: list[Program] = []
    threads = [
        threading.Thread(target=lambda: found.append(ready_program(home, print, never)))
        for _ in range(3)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert len(found) == 3
    assert all(p.intact() for p in found)
    assert len(github.asked) == 1


@pytest.mark.parametrize("works", [True, False])
def test_a_changed_program_is_fetched_anew_once(
    github: GitHub, home: Path, newest: Release, works: bool
) -> None:
    changed = put(home, newest, b"z" * len(BODY))
    if not works:
        github.answer = serve(b"y" * len(BODY))
        with pytest.raises(NoCodeMap):
            ready_program(home, print, never)
        assert not changed.path.exists()
    else:
        assert ready_program(home, print, never).path.read_bytes() == BODY
    assert len(github.asked) == 1


@pytest.mark.parametrize("state", ["works", "fails", "fails and the old one is changed"])
def test_a_new_version_beside_an_old_one(
    github: GitHub, home: Path, newest: Release, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    before = release("1.2.2")
    monkeypatch.setattr(program, "RELEASES", (newest, before))
    old = put(home, before, BODY if "changed" not in state else b"z" * len(BODY))
    lines: list[str] = []
    if state == "works":
        found = ready_program(home, lines.append, never)
        assert found.release is newest
        assert old.path.exists()  # until the first map with the new one
        remove_older(found)
        assert not old.path.parent.exists()
        assert found.intact()
        return
    github.answer = lambda request: request.send_error(503)
    if "changed" in state:
        with pytest.raises(NoCodeMap, match="GitHub answered 503"):
            ready_program(home, lines.append, never)
        return
    assert ready_program(home, lines.append, never) == old
    assert lines[-1] == (
        "using Graphify 1.2.2: Graphify couldn't be downloaded (GitHub answered 503)"
    )


def test_removing_older_ones_keeps_newer_and_unknown_folders(home: Path, newest: Release) -> None:
    used = put(home, newest)
    root = used.path.parent.parent
    for name in ("1.2.3-2", "1.10.0-1", "1.2.2-9", "0.9-1", "mine"):
        (root / name).mkdir()
    remove_older(used)
    assert sorted(p.name for p in root.iterdir()) == ["1.10.0-1", "1.2.3-1", "1.2.3-2", "mine"]


def test_a_cancel_stops_it_and_leaves_no_half_file(github: GitHub, home: Path) -> None:
    github.answer = dripping
    with pytest.raises(Stopped):
        ready_program(home, print, lambda: bool(github.asked))
    assert files(home) == []


def test_a_cancel_stops_the_wait_for_another_download(home: Path, newest: Release) -> None:
    root = home / "tools" / "graphify"
    root.mkdir(parents=True)
    with download.acquire_lock(root / "lock"), pytest.raises(Stopped):
        ready_program(home, print, lambda: True)


def test_a_system_without_a_program_asks_nobody(
    github: GitHub, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(program, "system", lambda: ("plan9", "mips"))
    with pytest.raises(NoCodeMap, match="^no code map on this system yet$"):
        ready_program(home, print, never)
    assert github.asked == []
    assert not (home / "tools").exists()
