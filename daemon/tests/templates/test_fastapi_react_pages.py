"""fastapi-react's smoke script reports on the UI spec's pages (T109), with a real browser.

Opt-in like ``test_fastapi_react_smoke.py``, whose project and checks it uses.
"""

from pathlib import Path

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
from tests.conftest import UNSANDBOXED
from tests.templates.test_fastapi_react_smoke import APP, clean, edit, project, pytestmark

__all__ = ["clean", "project", "pytestmark"]

PAGES = "frontend/scripts/smoke-pages.js"
SHELL = """\
import { HomePage } from "@/pages/home";

function Screen() {
  const path = location.pathname;
  if (path === "/") return <div data-screen="home"><HomePage /></div>;
  if (path === "/books") return <main data-screen="books">Books <a href="/x">Inside</a></main>;
  if (/^\\/books\\/\\d+$/.test(path)) return <main data-screen="book">One book</main>;
  if (path === "/loud") { console.error("loud page"); return <main data-screen="loud" />; }
  return <main>Not found</main>;
}

export function App() {
  if (location.pathname === "/bare") return <main data-screen="bare">No shell</main>;
  return (
    <div data-shell>
      <nav><a href="/">Home</a> <a href="/books">All
        books</a> <a href="/x" hidden>Hidden</a></nav>
      <Screen />
      <div data-shell hidden />
    </div>
  );
}
"""
HOME = DuePage("home", "/", True)
BOOKS = DuePage("books", "/books", True)
BOOK = DuePage("book", "/books/:id", True)


def smoke(project: Path, logs: Path, *pages: DuePage) -> tuple[GateRun, GateResult]:
    commands = {"smoke": "just smoke"}
    run = run_gates(project, commands, DEFAULT_TIMEOUTS, logs, sandbox=UNSANDBOXED, ui_pages=pages)
    return run, check_ui_shell(DueUi(pages, shell_due=True), run, required=True)


def test_pages_with_the_markers_pass(clean: Path, tmp_path: Path) -> None:
    (clean / APP).write_text(SHELL, encoding="utf-8")
    entry = '"book": (item) => `/books/${String(item.id)}`'
    edit(clean, PAGES, "PATHS = {}", f"PATHS = {{ {entry} }}")
    run, result = smoke(clean, tmp_path, HOME, BOOKS, BOOK)
    assert result.status is GateStatus.PASSED, (run.results[-1].excerpt, result.excerpt)
    assert result.notes == ()
    assert run.ui_report is not None
    assert [page.url for page in run.ui_report.pages] == ["/", "/books", "/books/1"]
    assert {tuple(page.links) for page in run.ui_report.pages} == {("Home", "All books")}


def test_a_page_outside_the_shell_and_one_that_isnt_found_fail(clean: Path, tmp_path: Path) -> None:
    (clean / APP).write_text(SHELL, encoding="utf-8")
    bare, gone = DuePage("bare", "/bare", True), DuePage("gone", "/gone", True)
    _, result = smoke(clean, tmp_path, HOME, bare, gone, BOOK)
    assert result.status is GateStatus.FAILED
    lines = result.excerpt.splitlines()
    assert lines[0] == (
        "/bare (screen 'bare') has no element with data-shell: render it inside the app shell"
    )
    assert lines[1].startswith("/gone (screen 'gone') has no element with data-screen=\"gone\"")
    assert lines[2] == "✓ / (screen 'home')"
    assert "smoke-pages.js has no entry for 'book'" in result.notes[0]


def test_an_error_on_a_page_fails_smoke_after_all_were_opened(clean: Path, tmp_path: Path) -> None:
    (clean / APP).write_text(SHELL, encoding="utf-8")
    loud = DuePage("loud", "/loud", True)
    run, result = smoke(clean, tmp_path, HOME, loud, BOOKS)
    log = (tmp_path / "smoke.log").read_text("utf-8")
    assert run.results[-1].status is GateStatus.FAILED
    assert "first browser error: console.error: loud page (on /loud)" in log
    assert result.status is GateStatus.NOT_CHECKED


def test_without_the_variables_nothing_is_reported(clean: Path, tmp_path: Path) -> None:
    run, _ = smoke(clean, tmp_path)
    assert run.results[-1].status is GateStatus.PASSED and run.ui_report is None
    assert "reported on" not in (tmp_path / "smoke.log").read_text("utf-8")
