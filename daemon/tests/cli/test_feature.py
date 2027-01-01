"""``spool feature``: write, list, show, change and plan a feature's brief."""

import hashlib
import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from spoolhq.cli import app, feature, plan
from spoolhq.services.agents import FakeRunner
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.uispec import parse_ui_spec, split_spec
from tests.conftest import (
    FIXTURES_DIR,
    FakeBackend,
    answered,
    commit_file,
    plan_transcript,
)
from tests.repo_plan import snapshot
from tests.services.planner.test_features import (
    TASK,
    library,  # noqa: F401 - a fixture
    planned,
    write,
)

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
NO_IMAGE = "reference: none"

pytestmark = pytest.mark.usefixtures("library")


def spool(*args: str, text: str | None = None) -> Result:
    return CliRunner().invoke(app, ["feature", *args], input=text)


@pytest.fixture(autouse=True)
def planner(fake_backend: FakeBackend) -> None:
    """The planner's program is there, so only the feature decides whether it can be planned."""
    fake_backend("claude-code-cli", FakeRunner([]))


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


def test_plan_says_why_a_feature_has_no_screens(
    library: Path,  # noqa: F811
    projects_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.context.ui_spec = True
    save_project(settings, projects_dir=projects_dir)
    example = EXAMPLE.replace("reference: docs/ui/references/loans.png (current)", NO_IMAGE)
    example = example.replace("reference: docs/ui/references/reminders.png (target)", NO_IMAGE)
    spec = parse_ui_spec(re.sub("source: .*", "source: app.py", example)).spec
    assert spec is not None
    for path, text in split_spec(spec, {}).items():
        commit_file(settings.repo_path, path, text, "spec")
    spool("add", "demo", "--title", "Loan reminders", text=TASK.split("\n\n", 1)[1])
    answer = answered({"tickets": [planned("T03")]}, TASK)
    reason = "<no_screens>Only the export changes.</no_screens>"
    files = [
        plan_transcript(tmp_path / "a.jsonl", reason),
        plan_transcript(tmp_path / "b.jsonl", answer),
    ]
    monkeypatch.setattr(plan, "make_runner", lambda _project: FakeRunner(files))
    result = spool("plan", "demo", "F01")
    assert result.exit_code == 0, result.output
    assert "no screens: Only the export changes." in result.output
    assert "None" not in result.output and "UI.md" not in result.output


def drafts(library: Path) -> None:  # noqa: F811
    """F01 with three drafts as the planner wrote them."""
    spool("add", "demo", "--title", "Loan reminders", text="Remind them.")
    hashes = {}
    for ticket_id in ("T34", "T35", "T36"):
        write(library, ticket_id, "draft", more="feature: F01\n")
        data = (library / f"tickets/{ticket_id}-old.md").read_bytes()
        hashes[ticket_id] = hashlib.sha256(data).hexdigest()
    (library / ".spoolhq").mkdir(exist_ok=True)
    record = {"tickets": hashes, "feature": {"id": "F01", "brief": "x"}}
    (library / ".spoolhq/plan.json").write_text(json.dumps(record), encoding="utf-8")


def edit_by_hand(library: Path, ticket_id: str) -> None:  # noqa: F811
    path = library / f"tickets/{ticket_id}-old.md"
    path.write_bytes(path.read_bytes() + b"Mine.\n")


def test_discard_asks_first(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(feature, "_at_a_terminal", lambda: True)
    drafts(library)
    question = "Discard F01 · Loan reminders and its 3 drafts?"
    before = snapshot(library)
    result = spool("discard", "demo", "F01", text="n\n")
    assert result.exit_code == 1 and result.output.startswith(f"{question} [y/N]: ")
    edit_by_hand(library, "T34")
    one = f"{question} 1 was edited by you: T34. [y/N]: "
    assert spool("discard", "demo", "F01", text="n\n").output.startswith(one)
    edit_by_hand(library, "T36")
    two = f"{question} 2 were edited by you: T34 and T36. [y/N]: "
    assert spool("discard", "demo", "F01", text="\n").output.startswith(two)
    assert snapshot(library).keys() == before.keys()
    result = spool("discard", "demo", "F01", text="y\n")
    assert result.exit_code == 0 and result.output.endswith("discarded F01, T34, T35, T36\n")
    assert [path.name[:3] for path in sorted((library / "tickets").iterdir())] == ["T01", "T02"]

    spool("add", "demo", "--title", "Fines", text="x")
    write(library, "T03", "draft", more="feature: F01\n")
    (library / "features/F01-fines.md").write_bytes(b"\xff")
    asked = "Discard F01 · F01-fines.md and its 1 draft? 1 was edited by you: T03. [y/N]: "
    assert spool("discard", "demo", "F01", text="y\n").output.startswith(asked)
    spool("add", "demo", "--title", "Fines", text="x")
    assert spool("discard", "demo", "F01", text="n\n").output.startswith(
        "Discard F01 · Fines? [y/N]: "
    )


def test_discard_without_a_terminal_needs_yes(library: Path) -> None:  # noqa: F811
    drafts(library)
    edit_by_hand(library, "T34")
    before = snapshot(library)
    result = spool("discard", "demo", "F01", text="y\n")
    assert result.exit_code == 1 and snapshot(library) == before
    assert (
        result.output == "error: not a terminal, so nothing was discarded; pass --yes to confirm\n"
    )
    result = spool("discard", "demo", "F01", "--yes")
    assert (result.exit_code, result.output) == (0, "discarded F01, T34, T35, T36\n")
    assert spool("list", "demo").output == "no features\n"


def test_discard_names_an_edited_ui_spec(
    library: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(feature, "_at_a_terminal", lambda: True)
    spool("add", "demo", "--title", "Fines", text="x")
    drafts(library)
    for path in [library / ".spoolhq/plan.json", *(library / "tickets").glob("T3*.md")]:
        text = path.read_text(encoding="utf-8").replace("F01", "F02")
        path.write_text(text, encoding="utf-8", newline="\n")
    plan_file = library / ".spoolhq/plan.json"
    record = json.loads(plan_file.read_text(encoding="utf-8"))
    for ticket_id in record["tickets"]:
        data = (library / f"tickets/{ticket_id}-old.md").read_bytes()
        record["tickets"][ticket_id] = hashlib.sha256(data).hexdigest()
    plan_file.write_text(json.dumps(record), encoding="utf-8")
    edit_by_hand(library, "T34")
    (library / "UI.md").write_bytes(b"Mine.\n")
    ui = {"draft": "x", "feature": {"feature": "F02", "commit": None, "present": "x"}}
    (library / ".spoolhq/ui-spec.json").write_text(json.dumps(ui), encoding="utf-8")
    asked = (
        "Discard F02 · Loan reminders and its 3 drafts? "
        "2 were edited by you: T34 and UI.md. [y/N]: "
    )
    result = spool("discard", "demo", "F02", text="y\n")
    assert result.output.startswith(asked)
    assert result.output.endswith("discarded F02, T34, T35, T36, UI.md\n")
    assert not (library / "UI.md").exists()


def test_a_brief_that_is_gone(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(feature, "_at_a_terminal", lambda: True)
    drafts(library)
    (library / "features/F01-loan-reminders.md").unlink()
    gone = "The brief of F01 is gone"
    assert spool("list", "demo").output.splitlines()[1].endswith(f"T34, T35, T36  {gone}")
    shown = spool("show", "demo", "F01").output
    assert f"error: {gone}\ncan't be planned: {gone}\ncan't be edited: {gone}\n" in shown
    assert "can't be discarded" not in shown
    asked = "Discard F01 and its 3 drafts? [y/N]: "
    assert spool("discard", "demo", "F01", text="y\n").output.startswith(asked)
    assert spool("list", "demo").output == "no features\n"


def test_edit_the_title(library: Path) -> None:  # noqa: F811
    spool("add", "demo", "--title", "Fines", text="Count them.")
    assert spool("edit", "demo", "F01", "--title", "Late fees").output == "changed F01\n"
    shown = spool("show", "demo", "F01").output
    assert shown.startswith("F01 · Late fees\n") and shown.endswith("\n\nCount them.\n")
    assert [path.name for path in (library / "features").iterdir()] == ["F01-fines.md"]
    result = spool("edit", "demo", "F01")
    assert result.exit_code == 1
    assert result.output == "error: nothing to change; pass --title, --file or both\n"


def test_show_says_what_stands_in_the_way(library: Path) -> None:  # noqa: F811
    spool("add", "demo", "--title", "Loan reminders", text="Remind \x1b[2Jthem.")
    shown = spool("show", "demo", "F01").output
    assert "can't be" not in shown and "\x1b" not in shown and "Remind \ufffd[2Jthem." in shown
    write(library, "T34", "ready", more="feature: F01\n")
    approved = "F01 is approved. Describe the change as a new feature"
    assert spool("show", "demo", "F01").output.splitlines()[3:6] == [
        f"can't be planned: {approved}",
        f"can't be edited: {approved}",
        "can't be discarded: F01 is approved and can't be discarded",
    ]
    (library / "features/F02-x.md").write_bytes(b"\xff")
    shown = spool("show", "demo", "F02").output
    assert shown.startswith("F02\nstate: draft\ntickets: none\nerror: features/F02-x.md: not UTF-8")
    assert "can't be discarded" not in shown


# --- bugs -----------------------------------------------------------------------------------


def bug(*args: str, text: str | None = None) -> Result:
    return CliRunner().invoke(app, ["bug", *args], input=text)


FIELDS = ("--happened", "It was 20 euros.", "--expected", "Never more than 5.")
REPORT = (
    "## What happened\n\nIt was 20 euros.\n\n## What should have happened\n\nNever more than 5.\n"
)


def test_report_list_show_and_change_a_bug(tmp_path: Path) -> None:
    assert bug("list", "demo").output == "no bugs\n"
    spool("add", "demo", "--title", "Loan reminders", text="Remind them.")
    made = bug("add", "demo", "--title", "Late", *FIELDS)
    assert made.output == "added B01 · Late\nplan it: spool bug plan demo B01\n"
    file = tmp_path / "bug.md"
    file.write_text(f"{REPORT}\n## How to get there\n\nReturn it.\n", encoding="utf-8")
    assert bug("add", "demo", "--title", "Two", "--file", str(file)).exit_code == 0
    assert [line.split()[0] for line in bug("list", "demo").output.splitlines()] == [
        "ID",
        "B01",
        "B02",
    ]
    assert "B0" not in spool("list", "demo").output and "F01" in spool("list", "demo").output

    assert bug("show", "demo", "B01").output.endswith(f"\n\n{REPORT}")
    assert bug("edit", "demo", "B01", "--steps", "Return\na book.").output == "changed B01\n"
    assert bug("show", "demo", "B01").output.endswith("## How to get there\n\nReturn\na book.\n")
    assert bug("edit", "demo", "B01", "--steps", "", "--title", "Fine").exit_code == 0
    shown = bug("show", "demo", "B01").output
    assert shown.startswith("B01 · Fine\n") and shown.endswith(f"\n\n{REPORT}")
    assert bug("edit", "demo", "B01", "--file", "-", text=file.read_text("utf-8")).exit_code == 0
    assert bug("discard", "demo", "B01", "--yes").output == "discarded B01\n"


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (
            ("add", "demo", "--title", "x", "--happened", "a"),
            "error: Say what should have happened",
        ),
        (("add", "demo", "--title", "x"), "error: Say what happened\nerror: Say what should"),
        (("add", "demo", "--title", "x", *FIELDS, "--file", "-"), "not both"),
        (("edit", "demo", "B01", "--expected", " "), "Say what should have happened"),
        (("edit", "demo", "B01"), "nothing to change"),
        (("edit", "demo", "B09", "--steps", "x"), "no bug B09 in project 'demo'"),
        (("show", "demo", "B9"), "no bug B9 in"),
    ],
)
def test_a_bug_that_is_refused(args: tuple[str, ...], why: str) -> None:
    bug("add", "demo", "--title", "Late", *FIELDS)
    result = bug(*args)
    assert result.exit_code == 1 and why in result.output


@pytest.mark.parametrize(
    "args", [("show",), ("edit", "--title", "x"), ("plan",), ("discard", "--yes")]
)
def test_each_command_refuses_the_other_kind(args: tuple[str, ...], library: Path) -> None:  # noqa: F811
    spool("add", "demo", "--title", "Loan reminders", text="Remind them.")
    bug("add", "demo", "--title", "Late", *FIELDS)
    before = snapshot(library)
    command, *more = args
    there = bug(command, "demo", "F01", *more)
    assert (there.exit_code, there.output) == (1, "error: F01 is a feature. Use spool feature\n")
    here = spool(command, "demo", "B01", *more)
    assert (here.exit_code, here.output) == (1, "error: B01 is a bug. Use spool bug\n")
    assert snapshot(library) == before
