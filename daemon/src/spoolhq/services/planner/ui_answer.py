"""What the design run answers, and every problem in it, as code sees it: the images, the spec
of a whole plan (``ui_changes.py`` has the one of a feature). Pure; the answer is untrusted."""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from spoolhq.services.planner.model import one_line
from spoolhq.services.planner.ui_present import UiWork
from spoolhq.services.planner.ui_routes import RouteNote, read_routes
from spoolhq.services.uispec import (
    UiSpec,
    check_references,
    check_sources,
    compare_specs,
    parse_ui_spec,
)

MAX_SHOWS = 200
_FENCE_RE = re.compile(r"\A```[A-Za-z]*\n(.*)\n```\Z", re.DOTALL)


def _shows(value: str | None) -> str | None:
    if value is None:
        return None
    value = one_line(value)
    if not value:
        raise ValueError("must say what the image shows, or be null")
    if len(value) > MAX_SHOWS:
        raise ValueError(f"has {len(value)} characters, at most {MAX_SHOWS}")
    return value


def _unused(value: str | None) -> str | None:
    return one_line(value) or None if value is not None else None


class ImageNote(BaseModel):
    """What the agent said about one reference image."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    file: str
    shows: Annotated[str | None, AfterValidator(_shows)]
    """None when the agent couldn't see the image."""
    unused: Annotated[str | None, AfterValidator(_unused)] = Field(default=None)
    """Why no screen uses the image."""


_IMAGES = TypeAdapter(tuple[ImageNote, ...])


@dataclass(frozen=True)
class Answer:
    text: str
    images: tuple[ImageNote, ...]
    errors: tuple[str, ...]
    changes: tuple[str, ...] = ()
    routes: tuple[RouteNote, ...] = ()
    notes: tuple[str, ...] = ()
    """What code did to the answer, for the user."""
    work: UiWork | None = None
    """For a feature: its part of the spec."""
    no_screens: str | None = None
    """For a feature: why it changes no screen; then there is no ``text``."""
    stop: str | None = None
    """Why planning stops here, without another attempt."""


def block_of(text: str, tag: str) -> str | None:
    """The last ``<tag>`` block, without a code fence around all of it."""
    end = text.rfind(f"</{tag}>")
    start = text.rfind(f"<{tag}>", 0, end) if end >= 0 else -1
    if start < 0:
        return None
    block = text[start + len(tag) + 2 : end].strip()
    fence = _FENCE_RE.match(block)
    return fence[1] if fence else block


def image_notes(text: str, sent: Sequence[str]) -> tuple[tuple[ImageNote, ...], list[str]]:
    """The ``<images>`` block, and what is wrong with it: one entry per image sent."""
    block = block_of(text, "images")
    if block is None:
        return (), ["no <images> block in the final message"] if sent else []
    try:
        notes = _IMAGES.validate_json(block)
    except ValidationError as exc:
        return (), [
            f"<images> {'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        ]
    listed = [note.file for note in notes]
    errors = [f"<images>: no entry for {file}" for file in sent if file not in listed]
    for file in dict.fromkeys(listed):
        if file not in sent:
            errors.append(f"<images>: {one_line(file)[:MAX_SHOWS]!r} is not a reference image")
        elif listed.count(file) > 1:
            errors.append(f"<images>: {file} has more than one entry")
    return notes, errors


def image_use(notes: Sequence[ImageNote], sent: Sequence[str], spec: UiSpec | None) -> list[str]:
    """Every image is a screen's reference in ``spec`` or has a reason why not."""
    screens = spec.screens if spec else ()
    used = {ref.path: screen.id for screen in screens for ref in screen.references}
    errors = []
    for note in notes:
        if note.file not in sent:
            continue
        if note.unused and note.file in used:
            errors.append(
                f"{note.file} is a reference of screen '{used[note.file]}' and has a reason "
                "in 'unused': it can't be both"
            )
        elif not note.unused and note.file not in used:
            errors.append(
                f"no screen uses {note.file}: make it its screen's reference, or say in "
                "'unused' why no screen uses it"
            )
    return errors


def not_opened(files: Collection[str]) -> list[str]:
    return [f"{file} was never opened with Read: open every image" for file in files]


def clean(final_text: str) -> str:
    # Half a surrogate pair can't be written to a file.
    return final_text.encode("utf-8", "replace").decode("utf-8").replace("\r\n", "\n")


def check_answer(
    final_text: str,
    sent: Sequence[str],
    unopened: Collection[str] = (),
    *,
    files: Collection[str] = (),
    routes: Sequence[str] = (),
    previous: UiSpec | None = None,
    final: bool = False,
) -> Answer:
    """The final message's spec and images with every problem in them. ``sent`` are the
    images the agent got, ``unopened`` those it should have opened with Read but didn't,
    ``files`` the repository's tracked files, ``routes`` those it got, ``previous`` the last
    spec. In the ``final`` answer a screen that is gone is only a change."""
    final_text = clean(final_text)
    notes, errors = image_notes(final_text, sent)
    errors += not_opened(unopened)
    block = block_of(final_text, "ui_spec")
    parsed = parse_ui_spec(block + "\n") if block is not None else None
    spec = parsed.spec if parsed is not None else None
    said: tuple[RouteNote, ...] = ()
    if routes:
        said, wrong = read_routes(block_of(final_text, "routes"), routes, spec)
        errors += wrong
    changes: tuple[str, ...] = ()
    if previous is not None and spec is not None:
        found = compare_specs(previous, spec, files, [r.route for r in said if r.reason])
        changes = tuple(change.text for change in found)
        errors += [
            f"{change.text}: add it with its id, or say in <routes> why its route is no screen"
            for change in found
            if change.unexplained and not final
        ]
    if parsed is None:
        return Answer("", notes, (*errors, "no <ui_spec> block in the final message"))
    text = f"{block}\n"
    errors += [p.message for p in parsed.problems if p.level == "error"]
    if spec is not None:
        errors += [p.message for p in check_references(spec, sent) if p.level == "error"]
        errors += [p.message for p in check_sources(spec, files)]
        if spec.no_ui is None and all(s.name != "Assumptions" for s in spec.shared):
            errors.append("the file has no '## Assumptions' section")
        errors += image_use(notes, sent, spec)
    return Answer(text, notes, tuple(errors), changes, said)
