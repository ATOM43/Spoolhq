"""Acceptance case files: the two kinds, the safe loader and the stable form SpoolHQ writes."""

from pathlib import Path

import pytest

from spoolhq.services.gates import (
    CaseError,
    Declined,
    case_path,
    dump_cases,
    load_cases,
    parse_case_file,
    parse_cases,
    written_by_spoolhq,
)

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
    found = load_cases(tmp_path, "tests/acceptance", "T03")
    assert found is not None and len(found.cases) == 2
    outside = tmp_path / "outside.yaml"
    outside.write_text(GOOD.replace("T03", "T04"), encoding="utf-8")
    try:
        (folder / "T04.yaml").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks need privileges here")
    with pytest.raises(CaseError, match="is not a regular file"):
        load_cases(tmp_path, "tests/acceptance", "T04")


STEPS = """\
ticket: T03
cases:
- name: an updated demand
  item: 1
  http:
    before:
    - {method: POST, path: /api/demands, body: {load_n: 120}}
    - {method: PUT, path: "/api/demands/{{step1.id}}", body: {load_n: 150}}
    method: GET
    path: "/api/demands/{{step1.id}}"
    status: 200
    json: {id: "{{step1.id}}", load_n: 150}
declined:
- {item: 2, reason: it is about the README}
"""


def test_steps_and_declined_items_parse_and_round_trip() -> None:
    found = parse_case_file(STEPS, "T03")
    [case] = found.cases
    assert case.http is not None
    assert [step.method for step in case.http.before] == ["POST", "PUT"]
    assert found.declined == [Declined(item=2, reason="it is about the README")]
    written = dump_cases("T03", tuple(found.cases), tuple(found.declined))
    assert parse_case_file(written, "T03") == found
    assert "before: []" not in dump_cases("T03", parse_cases(GOOD, "T03"))


@pytest.mark.parametrize(
    ("path", "json"),
    [("/api/demands/{{step3.id}}", "{}"), ("/api/demands/1", '{id: "{{step4.id}}"}')],
    ids=["path-uses-itself", "json-uses-a-later-step"],
)
def test_a_step_may_use_only_an_earlier_steps_id(path: str, json: str) -> None:
    text = STEPS.replace(
        'path: "/api/demands/{{step1.id}}"\n    status', f'path: "{path}"\n    status'
    )
    text = text.replace('json: {id: "{{step1.id}}", load_n: 150}', f"json: {json}")
    with pytest.raises(CaseError, match="not an earlier step"):
        parse_cases(text, "T03")


def test_a_step_reference_reads_the_same_quoted_or_not() -> None:
    unquoted = STEPS.replace('"{{step1.id}}"', "{{step1.id}}")
    assert unquoted != STEPS
    assert parse_case_file(unquoted, "T03") == parse_case_file(STEPS, "T03")


def test_a_file_spoolhq_wrote_is_told_from_one_someone_edited() -> None:
    written = dump_cases("T03", parse_cases(GOOD, "T03"))
    assert written_by_spoolhq(written)
    assert not written_by_spoolhq(written.replace("stdout: rev1", "stdout: rev2"))
    assert not written_by_spoolhq(GOOD)
    assert not written_by_spoolhq("")
