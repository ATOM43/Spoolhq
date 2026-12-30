"""How the planner read the task: the plan's ``understood``, shown before approval.

Code checks the form only: how many entries there are, each one's length and kind, and that the
parts of the task it rests on exist. Whether a reading is right is for the user to see.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from spoolhq.services.planner.model import PlanNote, Understood, one_line
from spoolhq.services.planner.task_parts import SHOWN, Part, shorten

MIN_ENTRIES = 3
MAX_ENTRIES = 10
MAX_TEXT = 200
MAX_SHOWN = 30
"""Good entries of an answer that still has too many after it was asked about."""
KINDS = ("assumed", "stated")


def _read(entry: Any, parts: Mapping[str, str]) -> Understood | str:
    """The entry, cleaned to one line, or what is wrong with it."""
    if not isinstance(entry, dict):
        return "isn't an object"
    text, kind, named = entry.get("text"), entry.get("kind"), entry.get("parts")
    text = one_line(text) if isinstance(text, str) else ""
    if not text:
        return "has no text"
    if len(text) > MAX_TEXT:
        return f"has {len(text)} characters, at most {MAX_TEXT}"
    if kind not in KINDS:
        return f"has the kind {shorten(str(kind), SHOWN)}, not stated or assumed"
    if not isinstance(named, list) or not named:
        return "names no part of the task"
    if unknown := [part for part in named if not isinstance(part, str) or part not in parts]:
        return f"names {shorten(str(unknown[0]), SHOWN)}, which is no part"
    return Understood(text, kind, {part: parts[part] for part in named})


def check_understood(
    raw: Any, parts: Sequence[Part]
) -> tuple[tuple[PlanNote, ...], tuple[Understood, ...]]:
    """What to ask about once in the plan's ``understood``, and its entries that are fine.
    ``raw`` is the agent's (untrusted)."""
    if not parts:
        return (), ()

    def note(message: str, count: int = 1) -> PlanNote:
        return PlanNote("not_understood", None, message, count=count)

    if not isinstance(raw, list):
        # Worse than any list with broken entries.
        return (note("the plan's understood is missing", MAX_ENTRIES + 1),), ()
    problems: list[PlanNote] = []
    if not MIN_ENTRIES <= len(raw) <= MAX_ENTRIES:
        problems.append(note(f"understood has {len(raw)} entries, not 3 to 10"))
    texts = {part.id: shorten(part.text, SHOWN) for part in parts}
    good: list[Understood] = []
    for number, entry in enumerate(raw, 1):
        found = _read(entry, texts)
        if isinstance(found, str):
            problems.append(note(f"entry {number} of understood {found}"))
        else:
            good.append(found)
    return tuple(problems[: MAX_ENTRIES + 1]), tuple(good[:MAX_SHOWN])
