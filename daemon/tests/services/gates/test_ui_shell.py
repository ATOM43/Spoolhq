"""The ``ui_shell`` gate: the page report a smoke command writes, and what it decides."""

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.gates import (
    DEFAULT_TIMEOUTS,
    DuePage,
    DueUi,
    GateResult,
    GateRun,
    GateStatus,
    check_ui_shell,
    run_gates,
)
from spoolhq.services.gates.ui_report import REPORT_FILE, UiReport, ask_for, read_report
from tests.conftest import UNSANDBOXED, fake_tool_cmd

HOME, BOOKS = DuePage("home", "/", True), DuePage("books", "/books", True)
BOOK, STARTED = DuePage("book", "/books/:id", True), DuePage("books", "/books", False)
LINKS = ["Books", "Add book"]
MISSING = "/books (screen 'books') has no element with data-shell: render it inside the app shell"


def entry(screen: str, **changes: Any) -> dict[str, Any]:
    found = {"shells": 1, "screens": [screen], "links": LINKS}
    return {"screen": screen, "url": f"/{screen}", "opened": True, "reason": "", **found, **changes}


def closed(screen: str, reason: str = "HTTP 404") -> dict[str, Any]:
    return {"screen": screen, "opened": False, "reason": reason}


def smoke(status: GateStatus = GateStatus.PASSED) -> GateResult:
    return GateResult("smoke", "just smoke", status, 0, 1.0, "", (), 0, False, None)


@pytest.fixture
def judge(tmp_path: Path) -> Callable[..., GateResult]:
    def check(
        pages: list[DuePage], *entries: dict[str, Any], required: bool = True, **due: Any
    ) -> GateResult:
        text = json.dumps({"version": 1, "pages": entries})
        (tmp_path / REPORT_FILE).write_text(text, encoding="utf-8")
        run = GateRun((smoke(),), read_report(pages, tmp_path))
        ui = DueUi(tuple(pages), **{"shell_due": True, **due})
        return check_ui_shell(ui, run, required=required)

    return check


Judge = Callable[..., GateResult]


def test_pages_inside_the_shell_pass_and_are_listed(judge: Judge) -> None:
    result = judge([HOME, BOOKS], entry("home"), entry("books"))
    assert result.status is GateStatus.PASSED and result.notes == ()
    assert result.excerpt == "✓ / (screen 'home')\n✓ /books (screen 'books')"


def test_a_page_without_the_shell_fails_and_says_what_to_add(judge: Judge) -> None:
    result = judge([HOME, BOOKS], entry("home"), entry("books", shells=0, screens=[]))
    assert result.status is GateStatus.FAILED
    assert result.excerpt.splitlines() == [MISSING, "✓ / (screen 'home')"]


def test_a_second_shell_fails_also_on_a_started_page(judge: Judge) -> None:
    for page in (BOOKS, STARTED):
        result = judge([page], entry("books", shells=2))
        assert result.status is GateStatus.FAILED
        assert "has 2 elements with data-shell" in result.excerpt


def test_another_screen_fails_a_complete_page_and_is_a_note_on_a_started_one(judge: Judge) -> None:
    other = entry("books", screens=["not-found"])
    result = judge([BOOKS], other)
    assert result.status is GateStatus.FAILED
    assert "data-screen=\"books\" inside the app shell (it shows 'not-found')" in result.excerpt
    started = judge([STARTED], other)
    assert started.status is GateStatus.PASSED
    assert "not finished yet" in started.excerpt and 'data-screen="books"' in started.notes[0]


def test_while_the_shell_isnt_due_a_page_without_one_doesnt_fail(judge: Judge) -> None:
    bare = entry("books", shells=0, screens=[])
    result = judge([HOME, BOOKS], entry("home"), bare, shell_due=False)
    assert result.status is GateStatus.PASSED and "/books" not in result.excerpt
    assert judge([BOOKS], bare, shell_due=False).status is GateStatus.NOT_CHECKED


def test_a_page_that_wasnt_opened(judge: Judge) -> None:
    result = judge([BOOKS, BOOK], entry("books"), closed("book", "no entry"))
    assert result.status is GateStatus.PASSED
    assert result.notes == ("/books/:id (screen 'book') wasn't opened: no entry",)
    failed = judge([HOME, BOOKS], entry("home"), closed("books"))
    assert failed.status is GateStatus.FAILED
    assert failed.excerpt.startswith("/books (screen 'books') wasn't opened: HTTP 404")
    assert judge([STARTED], closed("books")).status is GateStatus.NOT_CHECKED


def test_an_app_that_had_its_shell_is_checked_once_one_page_has_the_marker(judge: Judge) -> None:
    pages = [HOME, BOOKS, BOOK]
    bare = [entry(page.screen, shells=0, screens=[]) for page in pages]
    result = judge(pages, *bare, shell_existed=True)
    assert result.status is GateStatus.NOT_CHECKED and "no page has" in result.excerpt
    marked = judge(pages, entry("home"), bare[1], entry("book"), shell_existed=True)
    assert marked.status is GateStatus.FAILED and marked.excerpt.startswith(MISSING)


def test_links_that_differ_from_most_pages_are_a_note_with_both_lists(judge: Judge) -> None:
    pages = [HOME, BOOKS, BOOK]
    other = entry("book", links=["Home", "x" * 90])
    result = judge(pages, entry("home"), entry("books"), other)
    assert result.status is GateStatus.PASSED
    [note] = result.notes
    assert note.startswith("/books/:id (screen 'book') has other links")
    assert "'Home', 'xxx" in note and "most pages: 'Books', 'Add book'" in note
    assert f"note: {note}" in result.excerpt
    # Two against two: nothing says which is right.
    assert judge([HOME, BOOKS], entry("home"), entry("books", links=[])).notes == ()


def test_a_changed_note_is_no_progress(judge: Judge) -> None:
    pages = [HOME, BOOKS, BOOK, DuePage("a", "/a", True)]
    bare = entry("books", shells=0, screens=[])
    first = judge(pages, entry("home"), bare, entry("book"), entry("a"))
    second = judge(pages, entry("home"), bare, entry("book"), entry("a", links=[]))
    assert first.detail == second.detail and second.notes and not first.notes


@pytest.mark.parametrize(
    ("run", "why"),
    [
        (GateRun(()), "no commands.smoke"),
        (GateRun((smoke(GateStatus.NOT_CHECKED),)), "no commands.smoke"),
        (GateRun((smoke(GateStatus.SKIPPED),)), "didn't run"),
        (GateRun((smoke(GateStatus.FAILED),)), "the smoke check failed"),
    ],
)
def test_without_a_passed_smoke_nothing_is_checked(run: GateRun, why: str) -> None:
    result = check_ui_shell(DueUi((BOOKS,), shell_due=True), run, required=True)
    assert result.status is GateStatus.NOT_CHECKED and why in result.excerpt


def test_no_report_fails_only_when_the_project_declares_one(tmp_path: Path) -> None:
    run = GateRun((smoke(),), read_report([BOOKS], tmp_path))
    due = DueUi((BOOKS,), shell_due=True)
    assert check_ui_shell(due, run, required=False).status is GateStatus.NOT_CHECKED
    failed = check_ui_shell(due, run, required=True)
    assert failed.status is GateStatus.FAILED
    assert "wrote no page report" in failed.excerpt and "`just smoke`" in failed.excerpt
    # Nothing due: the report is never asked for, so it can't be missing.
    assert check_ui_shell(DueUi(), run, required=True).status is GateStatus.NOT_CHECKED


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (b" " * 2_000_000, "larger than 1,000,000 bytes"),
        (b"{", "isn't valid"),
        (b"\xff\xfe", "isn't valid"),
        (b"[" * 100_000, "isn't valid"),
        ({"version": 2, "pages": []}, "isn't valid: version"),
        ({"version": 1, "pages": [entry("books", shells="1")]}, "isn't valid: pages.0.shells"),
        ({"version": 1, "pages": [entry("books", extra=1)]}, "isn't valid: pages.0.extra"),
        ({"version": 1, "pages": [{"screen": "books", "opened": True}]}, "needs shells"),
        ({"version": 1, "pages": [entry("books")] * 61}, "isn't valid: pages"),
        ({"version": 1, "pages": [entry("books"), entry("x")]}, "'x', which wasn't asked for"),
        ({"version": 1, "pages": [entry("books"), entry("books")]}, "a page twice"),
        ({"version": 1, "pages": []}, "leaves out 'books'"),
    ],
    # Not the report itself: pytest puts the id in an environment variable, and Windows
    # allows 32,767 characters there.
    ids=lambda value: value if isinstance(value, str) else "report",
)
def test_an_unusable_report_says_why(tmp_path: Path, text: Any, why: str) -> None:
    content = text if isinstance(text, bytes) else json.dumps(text).encode()
    (tmp_path / REPORT_FILE).write_bytes(content)
    report = read_report([BOOKS], tmp_path)
    assert report.pages == () and report.problem is not None and why in report.problem


@pytest.mark.usefixtures("symlinks")
def test_a_link_is_never_read(tmp_path: Path) -> None:
    real = tmp_path / "real.json"
    real.write_text(json.dumps({"version": 1, "pages": [entry("books")]}), encoding="utf-8")
    (tmp_path / REPORT_FILE).symlink_to(real)
    assert "not a regular file" in str(read_report([BOOKS], tmp_path).problem)


@pytest.mark.skipif(sys.platform == "win32", reason="named pipes in a folder are POSIX only")
def test_a_pipe_is_never_read(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / REPORT_FILE)
    assert "not a regular file" in str(read_report([BOOKS], tmp_path).problem)


def test_texts_are_one_printable_line_and_secrets_are_removed(judge: Judge) -> None:
    key = "sk-ant-" + "api03-Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2"
    result = judge([BOOKS], closed("books", f"a\n✓ fake\x1b[31m {key}" + "y" * 900))
    [line] = result.excerpt.splitlines()
    assert line.isprintable() and "a ✓ fake\ufffd[31m" in line and key not in line
    assert len(line) < 400


def test_nothing_is_asked_without_pages(tmp_path: Path) -> None:
    assert ask_for([], {"A": "b"}, tmp_path) == {"A": "b"}
    assert not list(tmp_path.iterdir())


@pytest.mark.integration
def test_the_smoke_command_gets_the_pages_and_an_older_report_never_counts(tmp_path: Path) -> None:
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"version": 1, "pages": [entry("books")]}), encoding="utf-8")
    commands = {"smoke": fake_tool_cmd("ui-report", source.as_posix())}

    def run(*pages: DuePage) -> tuple[UiReport | None, str]:
        found = run_gates(
            tmp_path,
            commands,
            DEFAULT_TIMEOUTS,
            tmp_path / "logs",
            sandbox=UNSANDBOXED,
            ui_pages=pages,
        )
        return found.ui_report, (tmp_path / "logs" / "smoke.log").read_text("utf-8")

    report, log = run(BOOKS)
    assert report is not None and report.pages[0].links == LINKS
    assert '{"version": 1, "pages": [{"screen": "books", "route": "/books"}]}' in log
    source.unlink()
    again, _ = run(BOOKS)
    assert again == UiReport(problem="the smoke command wrote no page report")
    nothing, log = run()
    assert nothing is None and "asked: nothing" in log
