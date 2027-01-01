"""Reading and checking a UI spec: every problem in one go, and never an exception.

The text is untrusted. Nothing here backtracks, and every message quotes at most 80
characters of a value from the file.
"""

import re
import unicodedata
from collections.abc import Collection
from typing import cast, get_args

from spoolhq.services.uispec.model import (
    MAX_SCREEN_CHARS,
    MAX_SCREENS,
    MAX_SHARED_CHARS,
    Mark,
    ParsedUiSpec,
    Problem,
    Reference,
    Screen,
    Section,
    Shell,
    Source,
    Status,
    UiSpec,
    problem,
    quote,
    text_size,
)
from spoolhq.services.uispec.scan import Block, heading, scan

BOM = "\ufeff"
SHARED = ("Shell", "Tokens", "Components", "Flows", "Assumptions")
EXPECTED = ("Tokens", "Components", "Flows")
"""The shared sections whose absence is a note; Shell's is an error."""
NO_UI = "No UI"
ALLOWED = f"{', '.join(SHARED)}, 'Screen: <id>' or {NO_UI}"
FIELDS = ("route", "status", "reference", "from", "source")
SHELL_FIELDS = ("status", "source")
FORBIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
"""Unicode control, invisible formatting, undecodable and line-breaking characters."""

_NAMES = {name.casefold(): name for name in (*SHARED, NO_UI)}
_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_DRIVE_RE = re.compile(r"[A-Za-z]:")

Values = dict[str, list[tuple[int, str]]]
"""Per field, the line and the value of each time it is given."""


def parse_ui_spec(text: str, reachable: Collection[str] | None = None) -> ParsedUiSpec:
    """The spec in ``text``, or None when it has an error, and every problem found.
    ``reachable`` are the ids of the screens that need a way in when they are ``new``; by
    default all of them, as in the spec of a whole plan. In a spec that grew by features the
    others are there already, whatever their status says."""
    parser = _Parser(text.removeprefix(BOM).split("\n"), reachable)
    spec = parser.parse()
    problems = tuple(sorted(parser.problems, key=lambda found: found.line))
    failed = any(found.level == "error" for found in problems)
    return ParsedUiSpec(None if failed else spec, problems)


class _Parser:
    def __init__(self, lines: list[str], reachable: Collection[str] | None) -> None:
        self.lines = lines
        self.reachable = reachable
        self.problems: list[Problem] = []

    def add(self, code: str, line: int, section: str, text: str) -> None:
        self.problems.append(problem(code, line, section, text))

    def text(self, start: int, end: int) -> str:
        """The lines from ``start`` up to ``end``, exactly as in the file."""
        return "\n".join(self.lines[start:end]) + ("\n" if end < len(self.lines) else "")

    def filled(self, start: int, end: int) -> bool:
        return any(line.strip() for line in self.lines[start:end])

    def parse(self) -> UiSpec:
        found = scan(self.lines)
        self.check_preamble(found.blocks[0].start if found.blocks else len(self.lines))
        shared: dict[str, tuple[Block, Section]] = {}
        screens: list[tuple[str, Block]] = []
        size = 0
        for block in found.blocks:
            kind, colon, rest = block.name.partition(":")
            if colon and kind.strip().casefold() == "screen":
                screens.append((rest.strip(), block))
                continue
            name = _NAMES.get(block.name.casefold())
            line = block.start + 1
            if name is None:
                section = f"section {quote(block.name)}"
                self.add("unknown-section", line, section, f"the name must be {ALLOWED}")
                continue
            if name in shared:
                first = shared[name][1].line
                self.add("duplicate-section", line, name, f"is already on line {first}")
            text = self.text(block.start, block.end)
            before, size = size, size + text_size(text)
            if before <= MAX_SHARED_CHARS < size:
                total = sum(
                    text_size(self.text(other.start, other.end))
                    for other in found.blocks
                    if other.name.casefold() in _NAMES
                )
                self.add(
                    "shared-too-long",
                    line,
                    name,
                    f"the shared sections have {total} characters together, "
                    f"at most {MAX_SHARED_CHARS}",
                )
            shared.setdefault(name, (block, Section(name, line, text)))
        if found.unclosed is not None:
            line = found.unclosed + 1
            self.add("unclosed-fence", line, "code block", "is never closed")
        no_ui = shared.pop(NO_UI, None)
        if no_ui is not None:
            block, line = no_ui[0], no_ui[1].line
            if not self.filled(block.start + 1, block.end):
                self.add("empty-no-ui", line, NO_UI, "needs the reason why the task has no UI")
            if any(other.name.casefold() != NO_UI.casefold() for other in found.blocks):
                self.add("no-ui-not-alone", line, NO_UI, "can't stand next to any other section")
        shell = self.check_shared(shared) if no_ui is None else None
        read = self.screens(screens)
        if no_ui is not None:
            return UiSpec(no_ui=self.text(no_ui[0].start + 1, no_ui[0].end).strip())
        return UiSpec(tuple(section for _, section in shared.values()), read, shell=shell)

    def check_preamble(self, end: int) -> None:
        filled = [index for index in range(end) if self.lines[index].strip()]
        if filled and heading(self.lines[filled[0]], "#") is not None:
            filled = filled[1:]
        if filled:
            text = "no ticket gets the text before the first '##' section"
            self.add("stray-text", filled[0] + 1, "start of the file", text)

    def check_shared(self, shared: dict[str, tuple[Block, Section]]) -> Shell | None:
        """The shell, or None without a usable status."""
        for name in EXPECTED:
            if name not in shared:
                self.add("missing-section", 1, "", f"the file has no '## {name}' section")
        if "Shell" not in shared:
            self.add("missing-shell", 1, "", "the file has no '## Shell' section")
            return None
        block, line = shared["Shell"][0], shared["Shell"][1].line
        if not self.filled(block.start + 1, block.end):
            self.add("empty-shell", line, "Shell", "must not be empty")
            return None
        values, body = self.fields(block, "Shell", SHELL_FIELDS, MAX_SHARED_CHARS)
        if "status" not in values:
            message = (
                "status is missing: add 'status: existing', 'status: changed' or 'status: new' "
                "directly under the heading, and a blank line before the text"
            )
            self.add("missing-field", line, "Shell", message)
        status = self.status(values, "Shell")
        sources = self.sources(values, "Shell", status)
        if status is None:
            return None
        if status != "changed" and not self.filled(body, block.end):
            text = f"the shell of status {status} needs text after its fields and a blank line"
            self.add("empty-shell", line, "Shell", text)
        self.check_parts(block, body, "Shell", status)
        return Shell(status, sources)

    def screens(self, found: list[tuple[str, Block]]) -> tuple[Screen, ...]:
        if len(found) > MAX_SCREENS:
            line = found[MAX_SCREENS][1].start + 1
            text = f"the file has {len(found)} screens, at most {MAX_SCREENS}"
            self.add("too-many-screens", line, _label(found[MAX_SCREENS][0]), text)
        known = {screen_id for screen_id, _ in found}
        first: dict[str, int] = {}
        routes: dict[str, str] = {}
        screens = []
        for screen_id, block in found:
            line, section = block.start + 1, _label(screen_id)
            if not _ID_RE.fullmatch(screen_id):
                text = (
                    "the id must be lower-case letters, digits and hyphens, not start with "
                    "a hyphen, and have at most 40 characters"
                )
                self.add("bad-screen-id", line, section, text)
            if screen_id in first:
                text = f"is already on line {first[screen_id]}"
                self.add("duplicate-screen", line, section, text)
            first.setdefault(screen_id, line)
            screen = self.screen(screen_id, block, known, routes)
            if screen is not None:
                screens.append(screen)
        self.check_reachable(screens, known)
        return tuple(screens)

    def check_reachable(self, screens: list[Screen], known: set[str]) -> None:
        """Every new screen has a way in from one that exists, if any does."""
        there = known - set(known if self.reachable is None else self.reachable)
        if len(known) > MAX_SCREENS or not (there or any(s.status != "new" for s in screens)):
            return
        # A screen with a wrong status or 'from' has its own error, so it counts as reached.
        reached = known - {screen.id for screen in screens}
        waiting = []
        for screen in screens:
            wrong = any(s == screen.id or s not in known for s in screen.from_screens)
            if screen.status != "new" or wrong or screen.id in there:
                reached.add(screen.id)
            else:
                waiting.append(screen)
        while found := [s for s in waiting if not reached.isdisjoint(s.from_screens)]:
            reached.update(screen.id for screen in found)
            waiting = [screen for screen in waiting if screen.id not in reached]
        for screen in waiting:
            text = (
                "no existing or changed screen leads to this new one: add a 'from: …' line "
                "with the screen that does"
            )
            self.add("not-reachable", screen.line, _label(screen.id), text)

    def screen(
        self, screen_id: str, block: Block, known: set[str], routes: dict[str, str]
    ) -> Screen | None:
        """The screen, or None without a usable status."""
        line, section = block.start + 1, _label(screen_id)
        text = self.text(block.start, block.end)
        if (size := text_size(text)) > MAX_SCREEN_CHARS:
            message = f"has {size} characters, at most {MAX_SCREEN_CHARS}"
            self.add("screen-too-long", line, section, message)
        values, body = self.fields(block, section, FIELDS, MAX_SCREEN_CHARS)
        for key in ("route", "status", "reference"):
            if key not in values:
                message = f"{key} is missing: add a '{key}: …' line directly under the heading"
                self.add("missing-field", line, section, message)
        route = self.route(values, section, routes)
        status = self.status(values, section)
        references = self.references(values, section, status)
        for at, value in values.get("from", []):
            if value == screen_id or value not in known:
                why = "is this screen itself" if value == screen_id else "is not in the file"
                message = f"from must name another screen, and {quote(value)} {why}"
                self.add("bad-from", at, section, message)
        sources = self.sources(values, section, status)
        if status is None:
            return None
        if status == "new" and not self.filled(body, block.end):
            message = "a new screen needs text after its fields and a blank line"
            self.add("missing-text", line, section, message)
        self.check_parts(block, body, section, status)
        return Screen(
            id=screen_id,
            line=line,
            text=text,
            status=status,
            route=route,
            references=references,
            from_screens=tuple(value for _, value in values.get("from", [])),
            sources=sources,
        )

    def fields(
        self, block: Block, section: str, known: tuple[str, ...], limit: int
    ) -> tuple[Values, int]:
        """The values of the section's ``known`` fields, and the index where its text starts.
        ``limit`` is the section's own size limit."""
        values: Values = {}
        size = 0
        for index in range(block.start + 1, block.end):
            line = self.lines[index].removesuffix("\r")
            if not line.strip():
                return values, index
            size += len(line) + 1
            name, colon, value = line.partition(":")
            name = name.strip(" \t")
            key = name.lower()
            if colon and key in known:
                if key in ("route", "status") and key in values:
                    text = f"{key} is already on line {values[key][0][0]}"
                    self.add("duplicate-field", index + 1, section, text)
                else:
                    values.setdefault(key, []).append((index + 1, value.strip(" \t")))
            elif size > limit:
                continue  # Already too long: a megabyte of stray lines isn't worth listing.
            elif colon and _KEY_RE.fullmatch(name):
                text = f"unknown field {quote(name)}; the fields are {', '.join(known)}"
                self.add("unknown-field", index + 1, section, text)
            else:
                text = f"{quote(line)} is not a field; text starts after a blank line"
                self.add("not-a-field", index + 1, section, text)
        return values, block.end

    def route(self, values: Values, section: str, routes: dict[str, str]) -> str | None:
        """The route, None for ``none``; ``routes`` has the first screen of each so far."""
        for line, value in values.get("route", []):
            if value == "none":
                return None
            if not value.startswith("/") or _has_forbidden(value) or len(value.split()) != 1:
                text = f"route must be a path like /projects/:id, or none, not {quote(value)}"
                self.add("bad-route", line, section, text)
            elif value in routes:
                text = f"{routes[value]} has the same route {quote(value)}"
                self.add("same-route", line, section, text)
            else:
                routes[value] = section
            return value
        return None

    def status(self, values: Values, section: str) -> Status | None:
        for line, value in values.get("status", []):
            if value in get_args(Status):
                return cast(Status, value)
            text = f"status must be existing, changed or new, not {quote(value)}"
            self.add("bad-status", line, section, text)
        return None

    def sources(self, values: Values, section: str, status: Status | None) -> tuple[Source, ...]:
        found = values.get("source", [])
        for at, value in found:
            if wrong := _path_problem(value):
                self.add("bad-path", at, section, f"source {quote(value)} {wrong}")
            if status == "new":
                what = "shell" if section == "Shell" else "screen"
                self.add("unexpected-source", at, section, f"a new {what} has no source")
        if status in ("existing", "changed") and not found:
            message = f"status {status} needs at least one 'source: …' line"
            self.add("missing-source", values["status"][0][0], section, message)
        return tuple(Source(value, at) for at, value in found)

    def references(
        self, values: Values, section: str, status: Status | None
    ) -> tuple[Reference, ...]:
        found = values.get("reference", [])
        references = []
        for line, value in found:
            path, mark = _split_mark(value)
            if path == "none":
                if mark is not None or len(found) > 1:
                    text = "reference none must stand alone, without a mark or another reference"
                    self.add("bad-reference", line, section, text)
                continue
            if why := _path_problem(path):
                text = f"reference {quote(path)} {why}"
                self.add("bad-path", line, section, text)
                continue
            wanted = {
                "existing": "(current)" if mark != "current" else None,
                "changed": "(current) or (target)" if mark is None else None,
                "new": "(target) or no mark" if mark == "current" else None,
            }
            if status is not None and wanted[status]:
                text = f"a reference of status {status} needs {wanted[status]} after {quote(path)}"
                self.add("bad-mark", line, section, text)
            references.append(Reference(path, mark or "target", line))
        return tuple(references)

    def check_parts(self, block: Block, body: int, section: str, status: Status) -> None:
        """What is changed says how it is today and what changes."""
        if status != "changed":
            return
        what = "shell" if section == "Shell" else "screen"
        parts = [part for part in block.parts if part[1] >= body]
        ends = [index for _, index in parts[1:]] + [block.end]
        for wanted in ("Today", "Change"):
            matching = [
                (index, self.filled(index + 1, end))
                for (name, index), end in zip(parts, ends, strict=False)
                if name.casefold() == wanted.casefold()
            ]
            if not any(filled for _, filled in matching):
                line = matching[0][0] + 1 if matching else block.start + 1
                text = f"a changed {what} needs a '### {wanted}' part with text"
                self.add("missing-text", line, section, text)


def _label(screen_id: str) -> str:
    return f"screen {quote(screen_id)}"


def _split_mark(value: str) -> tuple[str, Mark | None]:
    """``home (old).png (target)`` → ``home (old).png`` and ``target``."""
    for mark in get_args(Mark):
        if value.endswith(f" ({mark})"):
            return value.removesuffix(f"({mark})").rstrip(" \t"), mark
    return value, None


def _path_problem(path: str) -> str | None:
    """Why ``path`` is not a repo-relative path, or None."""
    if not path:
        return "is empty: it must be a path in the repository"
    if path.startswith("/") or _DRIVE_RE.match(path):
        return "must be relative to the repository"
    if "\\" in path:
        return "must use / and not a backslash"
    if ".." in path.split("/"):
        return "must not contain '..'"
    return "must not contain control characters" if _has_forbidden(path) else None


def _has_forbidden(text: str) -> bool:
    return any(unicodedata.category(char) in FORBIDDEN_CATEGORIES for char in text)
