"""The order and the ids of findings, the kept reports and the comparison of two."""

from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.audit import PARTS, Part, Report, compare, last_reports, save_report
from spoolhq.services.audit.model import (
    KINDS,
    ORDER,
    WEIGHTS,
    Finding,
    Kind,
    Severity,
    finding,
    in_order,
)
from tests.conftest import fake_tool_cmd
from tests.services.audit.conftest import AWS, TOKEN, World, found


def report(*findings: Finding, **states: Any) -> Report:
    kept, left_out = in_order(findings)
    parts = [Part(name=name, **states.get(name, {"state": "measured"})) for name in PARTS]
    times = {"started_at": "", "ended_at": ""}
    return Report(number=1, commit="c", parts=parts, findings=kept, left_out=left_out, **times)


def test_worst_first_then_the_larger_number_then_the_path() -> None:
    found = [finding(kind, "a", "r", "t", severity=s) for kind, s in reversed(ORDER)]
    found += [finding("lint", "b", "r", "t", number=9), finding("lint", "0", "r", "t")]
    kept, left_out = in_order(found)
    assert [(item.kind, item.severity) for item in kept[: len(ORDER)]] == [*ORDER]
    assert [item.file for item in kept[len(ORDER) - 1 :]] == ["b", "0", "a"] and left_out == {}
    assert in_order(reversed(found)) == (kept, left_out)


def test_the_order_holds_what_was_asked_for() -> None:
    def weight(kind: Kind, severity: Severity | None = None) -> int:
        return WEIGHTS[kind, severity]

    assert ORDER[:2] == (("secret", None), ("security", "high"))
    assert weight("test") > weight("security", "medium") > weight("cycle")
    others = [row for row in ORDER if KINDS[row[0]] == "read" and row[0] != "security"]
    assert len(others) == 12 and len(set(ORDER)) == len(ORDER)
    assert all(weight("cycle") > weight(*row) > weight("lint") for row in others)
    assert weight("long_file") > weight("maybe_secret") > weight("lint")


def test_what_an_agent_read_is_never_cut() -> None:
    many = [finding("long_file", f"{n:04}", "r", "t") for n in range(510)]
    low = finding("dead_code", "a", "r", "t", severity="low")
    kept, left_out = in_order([*many, low])
    assert len(kept) == 500 and kept[-1] == low and len(left_out["long_file"]) == 11


def test_a_report_from_before_the_agent_read() -> None:
    old = report()
    old.parts = [part for part in old.parts if part.name != "read"]
    read = finding("layers", "a", "r", "t", severity="high")
    change = compare(old, report(read))
    assert (change.new, change.not_looked_at_before) == ([], [read.id])


def test_the_id_is_of_the_fault_only() -> None:
    one = finding("secret", "a.py", "AWS", "in line 1", line=1)
    assert one.id == finding("secret", "a.py", "AWS", "in line 9", line=9, number=3).id
    others = [("secret", "b.py", "AWS"), ("secret", "a.py", "GitHub"), ("lint", "a.py", "AWS")]
    kinds: list[tuple[Kind, str, str]] = others  # type: ignore[assignment]
    assert len({one.id, *(finding(*other, "t").id for other in kinds)}) == 4


def test_at_most_500_and_how_many_more_per_kind() -> None:
    many = [finding("lint", f"{n:04}", "lint", "t") for n in range(510)]
    found = report(*many, finding("secret", "a", "r", "t"), finding("long_file", "a", "r", "t"))
    assert len(found.findings) == 500 and found.findings[0].kind == "secret"
    assert {kind: len(ids) for kind, ids in found.left_out.items()} == {"lint": 12}
    same = compare(found, found)
    assert (same.new, same.gone, same.gone_left_out, len(same.left)) == ([], [], 0, 500)
    fewer = compare(found, report(*many[:5]))
    assert fewer.gone_left_out == 12 and len(fewer.gone) == 495


def test_the_last_ten_are_kept(tmp_path: Path) -> None:
    assert last_reports(tmp_path) == []
    for _ in range(12):
        save_report(tmp_path, report())
    folder = tmp_path / ".spoolhq" / "audit"
    assert sorted(int(path.stem) for path in folder.iterdir()) == list(range(3, 13))
    assert [item.number for item in last_reports(tmp_path)] == [12, 11]
    (folder / "12.json").write_text("{", encoding="utf-8")
    assert [item.number for item in last_reports(tmp_path)] == [11, 10]
    assert save_report(tmp_path, report()).number == 13


def test_new_gone_left_and_not_looked_at() -> None:
    lint, secret, test, cycle = (
        finding(kind, "a", "r", "t")
        for kind in ("lint", "secret", "test", "cycle")  # type: ignore[arg-type]
    )
    off = {"state": "not_measured", "reason": "why"}
    short = {"state": "measured", "complete": False}
    before = report(lint, secret, test, cycle, files=off)
    long = finding("long_file", "b", "r", "t")
    install = finding("install", None, "r", "t")
    now = report(secret, long, install, tests=off, cycles=short)
    change = compare(before, now)
    assert (change.new, change.left) == ([install.id], [secret.id])
    assert change.not_looked_at_before == [long.id]
    assert change.gone == [lint]
    assert change.not_looked_at == [test, cycle]


def contents(world: World) -> tuple[Report, str]:
    found = world.audit()
    parts = [part.model_copy(update={"seconds": 0.0}) for part in found.parts]
    same = found.model_copy(update={"parts": parts, "commit": ""})
    return found, same.model_dump_json()


@pytest.mark.integration
def test_the_same_commit_twice_and_with_other_line_ends_and_order(world: World) -> None:
    files = {
        "src/big.py": "x = 1\n" * 600,
        "src/a.py": f'\nk = "{AWS}"\n',
        "src/b.py": f'k = "{AWS}"\nj = "{TOKEN}"\n',
        "tests/test_a.py": "def test_a(): pass\n",
    }
    world.commit(files)
    world.commands(test=fake_tool_cmd("fail-test"), lint=world.says("src/a.py:1:1: E1 x\n"))
    one, two = contents(world), contents(world)
    assert one[1] == two[1] and len(one[0].findings) >= 6
    world.commit({name: text.replace("\n", "\r\n") for name, text in reversed(files.items())})
    crlf, _ = contents(world)
    assert crlf.findings == one[0].findings
    assert crlf.part("files").numbers == one[0].part("files").numbers


@pytest.mark.integration
def test_from_one_commit_to_the_next(world: World) -> None:
    first = {
        "moves.py": f'k = "{AWS}"\n',
        "old_name.py": "x = 1\n" * 600,
        "fixed.py": "x = 1\n" * 700,
        "tests/test_a.py": "x\n",
    }
    world.commit(first)
    world.commands(lint=world.says("fixed.py:1:1: E1 x\n"))
    before = world.audit()
    world.commit(
        {
            "moves.py": f'\n\n\nk = "{AWS}"\n',
            "old_name.py": None,
            "new_name.py": first["old_name.py"],
            "fixed.py": "x = 1\n",
        }
    )
    world.commands(lint=None)
    now = world.audit()
    change = compare(before, now)
    names = {item.id: item.file for item in now.findings}
    assert [names[key] for key in change.new] == ["new_name.py"]
    assert {item.file for item in change.gone} == {"old_name.py", "fixed.py"}
    assert "moves.py" in {names[key] for key in change.left}
    assert found(now, "secret")[0].line == 4
    assert [(item.kind, item.file) for item in change.not_looked_at] == [("lint", "fixed.py")]
    numbers = {(n.part, n.name): (n.before, n.now) for n in change.numbers}
    assert numbers["files", "lines"] == (1302, 606)
    assert numbers["files", ".py lines"] == (1302, 606)
    assert numbers["lint", "problems"] == (1, None)
