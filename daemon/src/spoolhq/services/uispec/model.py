"""The parsed UI spec, its limits, and the problems a file can have."""

from dataclasses import dataclass
from typing import Literal

MAX_SHARED_CHARS = 6_000
MAX_SCREEN_CHARS = 5_000
MAX_SCREENS = 60
MAX_QUOTE_CHARS = 80

Level = Literal["error", "note"]
Status = Literal["existing", "changed", "new"]
Mark = Literal["current", "target"]

CODES: dict[str, Level] = {
    "unclosed-fence": "error",
    "unknown-section": "error",
    "duplicate-section": "error",
    "missing-shell": "error",
    "empty-shell": "error",
    "shared-too-long": "error",
    "empty-no-ui": "error",
    "no-ui-not-alone": "error",
    "bad-screen-id": "error",
    "duplicate-screen": "error",
    "too-many-screens": "error",
    "screen-too-long": "error",
    "not-a-field": "error",
    "unknown-field": "error",
    "duplicate-field": "error",
    "missing-field": "error",
    "bad-route": "error",
    "bad-status": "error",
    "bad-reference": "error",
    "bad-mark": "error",
    "bad-path": "error",
    "bad-from": "error",
    "missing-source": "error",
    "unexpected-source": "error",
    "missing-text": "error",
    "missing-image": "error",
    "not-reachable": "error",
    "missing-source-file": "error",
    "missing-section": "note",
    "same-route": "note",
    "stray-text": "note",
    "no-reference": "note",
    "unused-image": "note",
    "route-not-found": "note",
}
"""Every problem code and its level; ``docs/ui-spec.md`` explains each."""


@dataclass(frozen=True, slots=True)
class Problem:
    code: str
    level: Level
    line: int
    """From 1; 1 for a problem of the whole file."""
    section: str
    """``Shell`` or ``screen 'demands'``; empty for a problem of the whole file."""
    message: str
    """Complete on its own: it starts with the section and the line, if there is one."""

    @property
    def why(self) -> str:
        """The message without its section and line, for a text that its reader doesn't see."""
        return self.message.removeprefix(f"{self.section}, line {self.line}: ")


@dataclass(frozen=True)
class Section:
    name: str
    """As in the format (``Shell``), however the file spells it."""
    line: int
    text: str
    """Exactly as in the file, from the heading to the next section."""


@dataclass(frozen=True)
class Reference:
    path: str
    mark: Mark
    line: int


@dataclass(frozen=True)
class Source:
    path: str
    line: int


@dataclass(frozen=True)
class Shell:
    """What the fields under ``## Shell`` say; its text is in ``UiSpec.shared``."""

    status: Status
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class Screen:
    id: str
    line: int
    text: str
    """Exactly as in the file, from the heading to the next section."""
    status: Status
    route: str | None
    """None for ``none``: a dialog or a desktop view."""
    references: tuple[Reference, ...]
    """Empty for ``none``."""
    from_screens: tuple[str, ...]
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class UiSpec:
    shared: tuple[Section, ...] = ()
    screens: tuple[Screen, ...] = ()
    no_ui: str | None = None
    """Why the task has no UI; then there are no sections and no screens."""
    shell: Shell | None = None
    """None only without a UI."""


@dataclass(frozen=True)
class ParsedUiSpec:
    spec: UiSpec | None
    """None when a problem is an error."""
    problems: tuple[Problem, ...]
    """Sorted by line."""


class UnknownScreenError(ValueError):
    """``select`` was asked for a screen the spec doesn't have."""


def problem(code: str, line: int, section: str, text: str) -> Problem:
    where = f"{section}, line {line}: " if section else ""
    return Problem(code, CODES[code], line, section, where + text)


def text_size(text: str) -> int:
    """Characters as the limits count them: a Windows line ending is one."""
    return len(text) - text.count("\r\n")


def quote(text: str) -> str:
    """The user's ``text`` for a message: one line, at most 80 characters, in quotes."""
    if len(text) > MAX_QUOTE_CHARS:
        text = text[: MAX_QUOTE_CHARS - 1] + "…"
    if not text.isprintable():
        text = "".join(char if char.isprintable() else "\ufffd" for char in text)
    return f"'{text}'"
