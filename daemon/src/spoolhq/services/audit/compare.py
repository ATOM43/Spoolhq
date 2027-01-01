"""What changed from one report to the next. Worked out when it is read, never stored."""

from collections.abc import Iterator

from pydantic import BaseModel

from spoolhq.services.audit.model import KINDS, Finding, Kind, PartName, Report


class NumberChange(BaseModel):
    part: PartName
    name: str
    """Like ``lines``, ``.py lines`` or ``src/ files``."""
    before: int | float | None
    now: int | float | None
    """Null: it wasn't measured."""


class Comparison(BaseModel):
    number: int
    """The report before."""
    commit: str
    new: list[str]
    """The ids of the findings that weren't there before."""
    left: list[str]
    """Those that were there already."""
    not_looked_at_before: list[str]
    """Those that may have been there: their part wasn't measured, or not to its end."""
    gone: list[Finding]
    """As the report before has them."""
    gone_left_out: int
    """More that are gone, of those that the report before left out."""
    not_looked_at: list[Finding]
    """Findings of the report before whose part wasn't measured this time, or not to its end,
    and those that the agent didn't look at again, which are in this report too."""
    numbers: list[NumberChange]


def _ids(report: Report) -> dict[str, Kind]:
    found = {item.id: item.kind for item in report.findings}
    return found | {key: kind for kind, ids in report.left_out.items() for key in ids}


def _numbers(report: Report) -> Iterator[tuple[tuple[PartName, str], int | float]]:
    for part in report.parts:
        for name, value in part.numbers.items():
            yield (part.name, name), value
        for table, sign in ((part.endings, ""), (part.folders, "/")):
            for row, count in table.items():
                yield (part.name, f"{row}{sign} files"), count.files
                yield (part.name, f"{row}{sign} lines"), count.lines
        if part.name == "tests" and part.numbers:
            yield (part.name, "seconds"), part.seconds


def compare(before: Report, now: Report) -> Comparison:
    def whole(report: Report, kind: Kind) -> bool:
        if KINDS[kind] == "read" and report is now:
            return True  # a report has every earlier one that isn't gone
        part = report.part(KINDS[kind])
        return part.state == "measured" and part.complete

    old, new = _ids(before), _ids(now)
    fresh = new.keys() - old.keys()
    gone = {key for key, kind in old.items() if key not in new and whole(now, kind)}
    missing = [item for item in before.findings if item.id not in new]
    was, now_is = dict(_numbers(before)), dict(_numbers(now))
    return Comparison(
        number=before.number,
        commit=before.commit,
        new=[i.id for i in now.findings if i.id in fresh and whole(before, i.kind)],
        left=[i.id for i in now.findings if i.id in old and i.looked_at],
        not_looked_at_before=[
            i.id for i in now.findings if i.id in fresh and not whole(before, i.kind)
        ],
        gone=[item for item in missing if item.id in gone],
        gone_left_out=len(gone - {item.id for item in missing}),
        not_looked_at=[
            *(item for item in now.findings if not item.looked_at),
            *(item for item in missing if item.id not in gone),
        ],
        numbers=[
            NumberChange(part=key[0], name=key[1], before=was.get(key), now=now_is.get(key))
            for key in dict.fromkeys((*now_is, *was))
        ],
    )
