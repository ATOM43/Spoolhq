"""``spool feature``: write, list, show, change and plan a feature's brief."""

from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from spoolhq.cli import app, plan
from spoolhq.services.agents import FakeRunner
from tests.conftest import answered, plan_transcript
from tests.services.planner.test_features import (
    TASK,
    library,  # noqa: F401 - a fixture
    planned,
)

pytestmark = pytest.mark.usefixtures("library")


def spool(*args: str, text: str | None = None) -> Result:
    return CliRunner().invoke(app, ["feature", *args], input=text)


def test_write_list_show_and_change(tmp_path: Path) -> None:
    assert spool("list", "demo").output == "no features\n"
    result = spool("add", "demo", "--title", "Loan reminders", text="Remind them.\n")
    assert result.output == "added F01 · Loan reminders\nplan it: spool feature plan demo F01\n"
    file = tmp_path / "brief.md"
    file.write_text("Count the fines.\n", encoding="utf-8")
    assert spool("add", "demo", "--title", "Fines", "--file", str(file)).exit_code == 0
    lines = [line.split() for line in spool("list", "demo").output.splitlines()]
    assert lines == [
        ["ID", "STATE", "TICKETS", "TITLE"],
        ["F01", "draft", "-", "Loan", "reminders"],
        ["F02", "draft", "-", "Fines"],
    ]
    assert spool("edit", "demo", "F02", "--file", "-", text="Other.").output == "changed F02\n"
    shown = spool("show", "demo", "F02").output
    assert shown.startswith("F02 · Fines\nstate: draft; created: 20")
    assert shown.endswith("\ntickets: none\n\nOther.\n")


@pytest.mark.parametrize(
    ("args", "text", "why"),
    [
        (("add", "demo", "--title", "x" * 81), "x", "title: must be one line of at most 80"),
        (("add", "demo", "--title", "x"), " ", "the text must not be empty"),
        (("add", "demo", "--title", "x", "--file", "none.md"), None, "cannot read the text"),
        (("add", "other", "--title", "x"), "x", "other"),
        (("show", "demo", "F09"), None, "no feature F09 in project 'demo'"),
        (("edit", "demo", "F09", "--file", "-"), "x", "no feature F09 in project 'demo'"),
        (("plan", "demo", "F09"), None, "no feature F09 in project 'demo'"),
        (("list", "other"), None, "other"),
    ],
)
def test_what_is_refused(args: tuple[str, ...], text: str | None, why: str) -> None:
    result = spool(*args, text=text)
    assert result.exit_code == 1 and why in result.output, result.output


def test_a_damaged_brief_is_named_beside_the_others(library: Path) -> None:  # noqa: F811
    spool("add", "demo", "--title", "Fines", text="x")
    (library / "features/F02-x.md").write_text("x", encoding="utf-8")
    result = spool("list", "demo")
    assert "F01" in result.output and "error: features/F02-x.md" in result.output


def test_plan_shows_what_plan_generate_shows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = TASK.split("\n\n", 1)[1]
    spool("add", "demo", "--title", "Loan reminders", text=text)
    answer = answered({"tickets": [planned("T03")]}, TASK)
    runner = FakeRunner(plan_transcript(tmp_path / "a.jsonl", answer))
    monkeypatch.setattr(plan, "make_runner", lambda _project: runner)
    result = spool("plan", "demo", "F01")
    assert result.exit_code == 0, result.output
    for shown in ("T03", "What the planner understood", "Loans are late."):
        assert shown in result.output
    shown = CliRunner().invoke(app, ["plan", "show", "demo"]).output
    assert "F01" in shown
    approved = CliRunner().invoke(app, ["plan", "approve", "demo"])
    assert approved.output.startswith("approved 1 ticket"), approved.output
    assert spool("show", "demo", "F01").output.splitlines()[1].startswith("state: open")
    result = spool("edit", "demo", "F01", "--file", "-", text="Other.")
    assert "F01 is approved. Describe the change as a new feature" in result.output
