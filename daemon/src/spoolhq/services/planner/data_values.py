"""Whether a ticket that reads the sample data is proved with a value from it (T134).

A number that the task already gives proves nothing: an item can copy it without a look at
the data. So at least one has to be in the files the ticket reads, or in their totals.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal, InvalidOperation

from spoolhq.services.planner.evidence import DataFile
from spoolhq.services.planner.model import PlannedTicket

# Signs are left out on both sides: "2.1 lower" and -2.1 are the same value.
_NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")
_ANY_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_DATA_NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_THOUSANDS_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def _values(numbers: Iterable[str]) -> set[Decimal]:
    """The numbers' values: ``1,440`` is 1440, ``1.50`` is 1.5, a version is none."""
    found = set()
    for number in numbers:
        plain = number.replace(",", "" if _THOUSANDS_RE.fullmatch(number) else ".")
        try:
            found.add(Decimal(plain))
        except InvalidOperation:
            continue
    return found


def _in_files(files: Mapping[str, DataFile]) -> set[Decimal]:
    found: set[str] = set()
    for file in files.values():
        try:
            text = file.path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue
        found.update(_DATA_NUMBER_RE.findall(text))
    return _values(found)


def _totals(read: Mapping[str, DataFile], files: Mapping[str, DataFile]) -> set[Decimal]:
    """The rows of each file in ``read``, and the files and rows of all of it and of its
    top-level folders."""
    roots = {name.split("/")[0] for name in read}
    groups = [[file] for file in read.values()] + [list(read.values())]
    groups += [[f for n, f in files.items() if n.split("/")[0] == root] for root in roots]
    counts = {sum(file.rows or 0 for file in group) for group in groups}
    counts |= {len(group) for group in groups if len(group) > 1}
    return {Decimal(count) for count in counts if count}


def lacks_data_value(
    ticket: PlannedTicket, items: Sequence[str], files: Mapping[str, DataFile], spec: str
) -> str | None:
    """What ``ticket`` reads of ``files`` when none of its ``items`` has a number from there
    that ``spec`` doesn't give; None when one has, or it reads none of them."""
    if ticket.needs_examples:
        return None
    read = {
        name: file
        for name, file in files.items()
        if any(name == path or name.startswith(f"{path}/") for path in ticket.inputs)
    }
    if not read:
        return None
    given = _values(_ANY_NUMBER_RE.findall(spec))
    new = _values(number for item in items for number in _NUMBER_RE.findall(item)) - given
    known = _in_files(read) | _totals(read, files)
    if new & known or not known - given:  # or the data has none to name
        return None
    return ", ".join(p for p in ticket.inputs if any(f"{n}/".startswith(f"{p}/") for n in read))
