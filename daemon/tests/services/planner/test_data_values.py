"""A ticket that reads the data is proved with a value from it (T134)."""

from pathlib import Path

import pytest

from spoolhq.services.planner import PlannedTicket
from spoolhq.services.planner.data_values import lacks_data_value
from spoolhq.services.planner.evidence import DataFile

SPEC = "Import the 9 files in data/. A limit of 30 days, 2,500 loans and 12mm."


@pytest.fixture
def files(tmp_path: Path) -> dict[str, DataFile]:
    a, b, c = tmp_path / "a.csv", tmp_path / "b.csv", tmp_path / "c.json"
    a.write_text("day,x\n1,-41.50\n30,2500\n2,12\n", encoding="utf-8")
    b.write_text("n\n77\n77\n77\n77\n", encoding="utf-8")
    c.write_text('{"big": 1.2e3, "name": "rev88"}', encoding="utf-8")
    return {
        "data/a.csv": DataFile(a, 3),
        "data/b.csv": DataFile(b, 4),
        "data/sub/c.json": DataFile(c, None),
    }


def lacks(files: dict[str, DataFile], item: str, *inputs: str, needs: str = "") -> str | None:
    ticket = PlannedTicket(
        id="T01",
        title="x",
        phase=0,
        purpose="x",
        estimate_h=1,
        scope=("x",),
        done_when=({"text": item},),  # type: ignore[arg-type]
        inputs=inputs,
        needs_examples=needs,
    )
    return lacks_data_value(ticket, [item], files, SPEC)


@pytest.mark.parametrize(
    ("item", "path", "fine"),
    [
        ("Reads the 9 files, 30 days, 2500 loans and 12 of x", "data", False),
        ("Reads them", "data", False),
        ("The smallest x is -41.5", "data", True),
        ("The smallest x is 41.5mm", "data/a.csv", True),
        ("The largest n is 77", "data/a.csv", False),  # of a file it doesn't read
        ("The largest n is 77", "data/b.csv", True),
        ("rev88 and T77 and v1.77 are no numbers from there", "data", False),
        ("The total is 1,200", "data/sub", True),
        ("It prints 7 rows", "data/a.csv", True),  # the folder's total
        ("It imports 3 files", "data", True),
        ("Reads nothing", "data/other.csv", True),
        ("Reads nothing", "dat", True),
    ],
)
def test_a_number_from_the_files_that_the_task_lacks(
    files: dict[str, DataFile], item: str, path: str, fine: bool
) -> None:
    assert lacks(files, item, path) == (None if fine else path)


def test_a_reason_excuses_it(files: dict[str, DataFile]) -> None:
    assert lacks(files, "Reads them", "data", needs="only the layout") is None
    assert lacks(files, "Reads them") is None


def test_data_without_a_new_number_asks_for_none(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_text("name\nada\n", encoding="utf-8")
    files = {"data/a.csv": DataFile(tmp_path / "a.csv", 30)}
    assert lacks(files, "Reads it", "data") is None
