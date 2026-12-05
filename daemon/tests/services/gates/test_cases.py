"""Acceptance case files: the two kinds, the safe loader and the stable form SpoolHQ writes."""

from pathlib import Path

import pytest

from spoolhq.services.gates import CaseError, case_path, dump_cases, load_cases, parse_cases

GOOD = """\
ticket: T03
cases:
- name: compare
  item: 2
  http: {method: GET, path: /api/compare?a=rev1, status: 200, json: {a: {rev: rev1, x: null}}}
- name: cli
  item: 3
  command: {argv: [just, cli], stdout: rev1}
"""


def test_both_kinds_parse_and_round_trip_through_the_written_form() -> None:
    cases = parse_cases(GOOD, "T03")
    http, command = cases
    assert http.http is not None and command.command is not None
    assert (http.http.status, http.http.json_subset) == (200, {"a": {"rev": "rev1", "x": None}})
    assert (command.command.argv, command.command.exit_code) == (["just", "cli"], 0)
    written = dump_cases("T03", cases)
    assert written.startswith("# Acceptance cases for T03, committed by SpoolHQ")
    assert parse_cases(written, "T03") == cases


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("!!python/object:os.system x", "not valid YAML"),
        ("ticket: T03\ncases: [{name: x, item: 1}]", "exactly one of 'http' or 'command'"),
        (
            "ticket: T03\ncases: [{name: x, item: 1, http: {method: GET, path: x, status: 200}}]",
            "cases.0.http.path",
        ),
        (
            'ticket: T03\ncases: [{name: x, item: 1, http: {method: GET, path: /, status: "200"}}]',
            "cases.0.http.status",
        ),
        ("ticket: T03\ncases: [{name: x, item: 1, command: {argv: [], stdout: a}}]", "argv"),
        ("ticket: T03\ncases: [{name: x, item: 1, command: {argv: [a], stdout: ''}}]", "stdout"),
        ("ticket: T03\ncases: [{name: x, item: 0, command: {argv: [a], stdout: b}}]", "item"),
        ("ticket: T03\ncases: []\nwhen: always", "when"),
        ("ticket: T04\ncases: []", "the file is for T04, not T03"),
        ("x" * 300_000, "more than 256,000 bytes"),
    ],
    ids=[
        "python-tag",
        "no-kind",
        "relative-path",
        "string-status",
        "empty-argv",
        "empty-stdout",
        "item-0",
        "unknown-key",
        "other-ticket",
        "too-big",
    ],
)
def test_an_invalid_file_is_refused_with_where(text: str, message: str) -> None:
    with pytest.raises(CaseError, match=message):
        parse_cases(text, "T03")


def test_loading_reads_the_tickets_file_and_refuses_a_symlink(tmp_path: Path) -> None:
    assert case_path("tests/acceptance/", "T03") == "tests/acceptance/T03.yaml"
    assert load_cases(tmp_path, "tests/acceptance", "T03") is None
    folder = tmp_path / "tests" / "acceptance"
    folder.mkdir(parents=True)
    (folder / "T03.yaml").write_text(GOOD, encoding="utf-8")
    assert len(load_cases(tmp_path, "tests/acceptance", "T03") or ()) == 2
    outside = tmp_path / "outside.yaml"
    outside.write_text(GOOD.replace("T03", "T04"), encoding="utf-8")
    try:
        (folder / "T04.yaml").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks need privileges here")
    with pytest.raises(CaseError, match="is not a regular file"):
        load_cases(tmp_path, "tests/acceptance", "T04")
