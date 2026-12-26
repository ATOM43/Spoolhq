"""The contract with a project's smoke command for the UI's pages (T109).

SpoolHQ knows no browser: it writes which pages are due to a file in the run's data directory,
named in ``SPOOLHQ_UI_PAGES``, and the smoke command writes what it found on them to
``SPOOLHQ_UI_REPORT``. The report comes from code an agent wrote, so nothing in it is trusted:
its size, its form and its pages are checked, and every text is cut to one printable line.
See ``docs/gates.md#pages-and-the-app-shell``.
"""

import json
import os
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

PAGES_VAR = "SPOOLHQ_UI_PAGES"
REPORT_VAR = "SPOOLHQ_UI_REPORT"
PAGES_FILE = "ui-pages.json"
REPORT_FILE = "ui-report.json"
MAX_REPORT_BYTES = 1_000_000
MAX_PAGES = 60
"""As many as a UI spec has screens."""
MAX_TEXT = 80
MAX_REASON = 300


def one_line(text: str, limit: int = MAX_TEXT) -> str:
    """``text`` as one printable line of at most ``limit`` characters."""
    line = " ".join(text[: limit * 10].split())
    line = "".join(char if char.isprintable() else "\ufffd" for char in line)
    return line if len(line) <= limit else line[: limit - 1] + "…"


Text = Annotated[str, AfterValidator(one_line)]
Reason = Annotated[str, AfterValidator(lambda text: one_line(text, MAX_REASON))]


@dataclass(frozen=True)
class DuePage:
    """A page the smoke command is asked to open. Both texts come from the UI spec."""

    screen: str
    route: str
    complete: bool
    """Every ticket that names its screen is done or the current one; otherwise it is only
    started, and others still build on it."""

    @property
    def has_parameter(self) -> bool:
        return any(part.startswith(":") for part in self.route.split("/"))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ReportedPage(_Strict):
    screen: Text
    url: Text = ""
    opened: bool
    reason: Reason = ""
    """Why it wasn't opened."""
    shells: int = Field(default=0, ge=0)
    """How many visible elements have ``data-shell``."""
    screens: list[Text] = []
    """The ``data-screen`` of each visible element inside the shell."""
    links: list[Text] = []
    """The texts of the links inside the shell but outside the screen, in order."""

    @model_validator(mode="after")
    def _says_what_it_found(self) -> Self:
        missing = [n for n in ("shells", "screens", "links") if n not in self.model_fields_set]
        if self.opened and missing:
            raise ValueError(f"an opened page needs {', '.join(missing)}")
        return self


class _Report(_Strict):
    version: Literal[1]
    pages: list[ReportedPage] = Field(max_length=MAX_PAGES)


@dataclass(frozen=True)
class UiReport:
    """What the smoke command said, or why that can't be used."""

    pages: tuple[ReportedPage, ...] = ()
    problem: str | None = None


def ask_for(pages: Sequence[DuePage], env: Mapping[str, str], data: Path) -> dict[str, str]:
    """``env`` with both variables, the pages written to ``data``, the run's own new directory;
    ``env`` as it is without pages."""
    if not pages:
        return dict(env)
    asked = {"version": 1, "pages": [{"screen": p.screen, "route": p.route} for p in pages]}
    (data / PAGES_FILE).write_text(json.dumps(asked, indent=2) + "\n", encoding="utf-8")
    return {**env, PAGES_VAR: str(data / PAGES_FILE), REPORT_VAR: str(data / REPORT_FILE)}


def read_report(pages: Sequence[DuePage], data: Path) -> UiReport:
    """The report in ``data``. It has to be a regular file with exactly one entry for each of
    ``pages``; the pages are in that order."""
    try:
        text = _read(data / REPORT_FILE)
    except FileNotFoundError:
        return UiReport(problem="the smoke command wrote no page report")
    except (OSError, ValueError) as exc:
        why = exc.strerror if isinstance(exc, OSError) else str(exc)
        return UiReport(problem=f"the page report can't be read: {why}")
    try:
        found = _Report.model_validate_json(text)
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        said = one_line(f"{where}: {first['msg']}" if where else first["msg"], MAX_REASON)
        return UiReport(problem=f"the page report isn't valid: {said}")
    by_screen = {page.screen: page for page in found.pages}
    asked = [page.screen for page in pages]
    if len(by_screen) != len(found.pages):
        return UiReport(problem="the page report has a page twice")
    if unknown := [screen for screen in by_screen if screen not in asked]:
        return UiReport(problem=f"the page report has '{unknown[0]}', which wasn't asked for")
    if missing := [screen for screen in asked if screen not in by_screen]:
        return UiReport(problem=f"the page report leaves out '{missing[0]}'")
    return UiReport(tuple(by_screen[screen] for screen in asked))


def _read(path: Path) -> bytes:
    """A regular file's bytes; never through a link, and never waiting on a pipe."""
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("it is not a regular file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as file:
        content = file.read(MAX_REPORT_BYTES + 1)
    if len(content) > MAX_REPORT_BYTES:
        raise ValueError(f"it is larger than {MAX_REPORT_BYTES:,} bytes")
    return content
