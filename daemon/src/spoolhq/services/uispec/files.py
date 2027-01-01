"""The committed form of a spec: ``docs/ui/spec.md`` and one file per screen.

``split_spec`` makes the files and ``join_spec`` one spec's text from them again. Every
section keeps its exact text both ways. Screen ids are checked by ``parse_ui_spec``, so
they are safe in a path.
"""

import re
from collections.abc import Mapping

from spoolhq.services.uispec.model import Screen, UiSpec
from spoolhq.services.uispec.scan import scan
from spoolhq.services.uispec.select import joined, same_text, shared_text

SPEC_FILE = "docs/ui/spec.md"
SCREENS_DIR = "docs/ui/screens"
FIRST_LINE = "<!-- SpoolHQ writes this file. To change it, generate and approve a new plan. -->"
_LISTED_RE = re.compile(r"- \[([a-z0-9-]+)\]\(")


def screen_file(screen_id: str) -> str:
    return f"{SCREENS_DIR}/{screen_id}.md"


def is_ours(text: str) -> bool:
    """Whether SpoolHQ wrote the file with this text; any other one is the user's."""
    return text.split("\n", 1)[0].rstrip("\r") == FIRST_LINE


def _head_and_rest(section: str) -> tuple[str, str]:
    """A screen's heading and fields, and what follows from the first blank line on."""
    lines = section.split("\n")
    end = next((n for n, line in enumerate(lines) if not line.strip()), len(lines))
    return "\n".join(lines[:end]), "\n".join(lines[end:])


def _sections(text: str) -> str:
    """A committed file's text without what stands before its first section."""
    lines = text.split("\n")
    blocks = scan(lines).blocks
    return "\n".join(lines[blocks[0].start :]) if blocks else ""


def _screen_section(screen: Screen, before: str | None) -> str:
    """The screen's text; an ``existing`` one keeps the description in ``before``, whatever
    the new spec says about it."""
    if screen.status != "existing" or before is None:
        return screen.text
    head = _head_and_rest(screen.text)[0]
    kept = _head_and_rest(_sections(before))[1]
    return f"{head}\n{kept}" if kept.strip() else screen.text


def split_spec(spec: UiSpec, before: Mapping[str, str]) -> dict[str, str]:
    """The files of a ``spec`` with a UI, by path. ``before`` are the committed ones that
    SpoolHQ wrote, for the descriptions of finished screens."""
    listed = [
        f"- [{s.id}](screens/{s.id}.md): `{s.route or 'none'}`, {s.status}\n" for s in spec.screens
    ]
    index = joined([shared_text(spec), "## Screens\n\n" + "".join(listed)])
    files = {SPEC_FILE: f"{FIRST_LINE}\n\n{index}"}
    for screen in spec.screens:
        path = screen_file(screen.id)
        files[path] = f"{FIRST_LINE}\n\n{_screen_section(screen, before.get(path))}"
    return files


def keep_unchanged(files: Mapping[str, str], before: Mapping[str, str]) -> dict[str, str]:
    """``files``, each as it is in ``before`` when its sections say the same there."""
    return {
        path: before[path]
        if path in before and same_text(_sections(before[path]), _sections(text))
        else text
        for path, text in files.items()
    }


def join_spec(files: Mapping[str, str]) -> str:
    """The files of ``split_spec`` as the text of one spec, the screens in the order in which
    ``spec.md`` lists them. KeyError for a file that is missing."""
    lines = files[SPEC_FILE].split("\n")
    blocks = scan(lines).blocks
    start = blocks[0].start if blocks else len(lines)
    end = next((b.start for b in reversed(blocks) if b.name == "Screens"), len(lines))
    ids = [match[1] for line in lines[end:] if (match := _LISTED_RE.match(line))]
    shared = "".join(f"{line}\n" for line in lines[start:end])
    return joined([shared, *(_sections(files[screen_file(i)]) for i in ids)])
