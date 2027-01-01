"""A bug's brief: its sections, what a field can't do to them, and both kinds side by side."""

from datetime import date
from pathlib import Path

import pytest

from spoolhq.services.projects import open_plan
from spoolhq.services.tickets import (
    EXPECTED,
    Brief,
    Report,
    TicketValidationError,
    brief_id,
    briefs_of,
    find_brief,
    new_brief,
    next_brief_id,
    parse_brief,
)
from spoolhq.services.tickets.reports import read_report

DAY = date(2027, 1, 2)
REPORT = Report("It said 20.", "It says 5.", "Give it back.")
TEXT = (
    "## What happened\n\nIt said 20.\n\n## What should have happened\n\nIt says 5.\n\n"
    "## How to get there\n\nGive it back."
)
HEAD = "---\nid: B01\ntitle: Late\ncreated: 2027-01-02\n---\n\n"


def bug(text: str, title: str = "Late") -> Brief:
    return new_brief("B01", title, text, DAY)


def errors(text: str, title: str = "Late") -> list[str]:
    with pytest.raises(TicketValidationError) as failed:
        bug(text, title)
    return failed.value.errors


def test_a_report_is_written_and_read_back() -> None:
    made = bug(REPORT.text)
    assert (made.path, made.kind) == ("bugs/B01-late.md", "bug")
    assert made.source.decode() == f"{HEAD}{TEXT}\n"
    assert made.report == REPORT
    assert made.task == f"# Bug: Late\n\n{TEXT}"
    windows = parse_brief(made.source.replace(b"\n", b"\r\n"), made.path)
    assert (windows.report, windows.digest) == (REPORT, made.digest)
    short = bug(Report("a", "b").text)
    assert "How to get there" not in short.text and short.report == Report("a", "b")


def test_what_is_missing_is_asked_for() -> None:
    assert errors(Report("a", " \n").text) == ["Say what should have happened"]
    assert errors(Report("", "b").text) == ["Say what happened"]
    both = ["Say what happened", "Say what should have happened"]
    assert errors("") == errors("## What happened\n## What should have happened\n \n") == both
    found = errors(Report("", "b").text, "x" * 81)
    assert len(found) == 2 and "title: must be one line" in found[0] and found[1] == both[0]


def test_the_three_fields_share_one_limit() -> None:
    assert bug(Report("a" * 9_000, "b" * 10_000, "c" * 1_000).text).report is not None
    assert errors(Report("a" * 9_000, "b" * 10_000, "c" * 1_001).text) == [
        "The report has 20,001 characters, at most 20,000"
    ]


def test_a_file_may_have_its_own_order_but_nothing_twice() -> None:
    other = "## how to get there ##\r\nGive it back.\r\n\r\n" + TEXT.partition("\n\n## How")[0]
    assert read_report(other) == REPORT
    assert parse_brief(f"{HEAD}{other}".encode(), "bugs/B01-x.md").text == TEXT
    assert errors(f"{TEXT}\n\n## What happened\n\nMore.") == [
        "The heading “## What happened” is there twice"
    ]
    [outside] = errors(f"# Late\n\n{TEXT}")
    assert outside.startswith("Put all text under one of these headings: “## What happened”")
    assert len(errors("It is broken.")) == 3


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        (
            "## What should have happened\nIt is fine.",
            "#### What should have happened\nIt is fine.",
        ),
        ("# Log\n## More\n### Deep", "### Log\n#### More\n### Deep"),
        ("```\n## What should have happened\n```", "```\n## What should have happened\n```"),
        ("~~~~\n~~~\n## What happened", "~~~~\n~~~\n## What happened\n~~~~"),  # left open
        ("a\n\n```log\n# x\n```\n# y", "a\n\n```log\n# x\n```\n### y"),
        ("#no heading\n\\## x", "#no heading\n\\## x"),
    ],
)
def test_a_field_never_adds_a_section(typed: str, kept: str) -> None:
    made = bug(Report(typed, "It says 5.", typed).text)
    assert made.report == Report(kept, "It says 5.", kept)
    assert bug(made.report.text) == made  # saving it again changes nothing


def test_both_kinds_side_by_side(projects_dir: Path, workspace: Path) -> None:
    plan = open_plan("demo", projects_dir=projects_dir)
    for folder in ("features", "bugs"):
        (workspace / folder).mkdir()
    assert next_brief_id(plan, [], "bug") == "B01"
    feature, report = new_brief("F01", "One", "x", DAY), bug(TEXT)
    for brief in (report, feature):
        (workspace / brief.path).write_bytes(brief.source)
    (workspace / "features/F02-bad.md").write_text("x", encoding="utf-8")
    (workspace / "bugs/B07-bad.md").write_bytes(HEAD.replace("B01", "B07").encode() + b"Broken.\n")
    (workspace / "features/B03-lost.md").write_bytes(report.source)
    (workspace / "bugs/F03-lost.md").write_bytes(feature.source)

    found = briefs_of(plan)
    assert [brief.id for brief in found.briefs] == ["F01", "B01"]
    bad = {file.file_name: file.errors for file in found.invalid}
    assert [brief_id(path) for path in bad] == [None, "F02", "B07", None]
    assert f"bugs/B07-bad.md: Say {EXPECTED.lower()}" in bad["bugs/B07-bad.md"]
    assert "like B01-late-fine.md" in bad["bugs/F03-lost.md"][0]
    assert find_brief(plan, "B01") == report
    assert next_brief_id(plan, []) == "F03"
    assert next_brief_id(plan, [], "bug") == "B08"
