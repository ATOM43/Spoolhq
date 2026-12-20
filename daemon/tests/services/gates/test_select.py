"""T93: a ``before`` step's ``select`` binds one field of the one list element its
``where`` matches, and later steps use it as ``{{name}}``, safely."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.gates import CaseError, GateStatus
from spoolhq.services.gates.acceptance import fill, select_value
from spoolhq.services.gates.cases import Select, parse_cases
from tests.services.gates.test_acceptance import COMMAND, PYTHON, app, cases, run

ROWS = [{"id": 1, "name": "Bracket"}, {"id": 2, "name": "Lens"}, {"id": "3", "name": "Lens"}]


def select(where: dict[str, Any], field: str = "id") -> Select:
    return Select.model_validate({"where": where, "field": field, "as": "x"})


# --- the selector ------------------------------------------------------------------------


def test_a_where_matching_exactly_one_element_binds_its_field() -> None:
    assert select_value(select({"name": "Bracket"}), ROWS) == (1, None)


def test_zero_matches_is_an_error_naming_the_count_and_the_where() -> None:
    value, why = select_value(select({"name": "Spring"}), ROWS)
    assert value is None
    assert why == 'select where {"name": "Spring"} matched 0 elements, not exactly 1'


def test_two_matches_is_an_error_naming_the_count() -> None:
    assert "matched 2 elements, not exactly 1" in str(select_value(select({"name": "Lens"}), ROWS))


def test_a_where_with_two_pairs_needs_both() -> None:
    assert select_value(select({"name": "Lens", "id": 2}), ROWS) == (2, None)
    assert "matched 0" in str(select_value(select({"name": "Bracket", "id": 2}), ROWS)[1])


def test_a_type_mismatch_does_not_match() -> None:
    assert "matched 0" in str(select_value(select({"id": 1}), [{"id": "1"}])[1])
    assert "matched 0" in str(select_value(select({"id": 1}), [{"id": 1.0}, {"id": True}])[1])


@pytest.mark.parametrize(("found", "named"), [({"id": 1}, "an object"), ("x", '"x"'), (None, "")])
def test_select_on_anything_but_a_list_names_what_came_back(found: Any, named: str) -> None:
    why = select_value(select({"id": 1}), found)[1]
    assert why is not None and why.startswith("select needs a JSON list, but the response was")
    assert named in why


def test_a_missing_field_is_an_error() -> None:
    why = select_value(select({"name": "Bracket"}, field="code"), ROWS)[1]
    assert why == 'select where {"name": "Bracket"}: the element has no field \'code\''


@pytest.mark.parametrize("value", [{"a": 1}, [1], None])
def test_a_field_that_is_not_a_single_value_is_an_error(value: Any) -> None:
    why = select_value(select({"name": "B"}), [{"name": "B", "id": value}])[1]
    assert why is not None and why.endswith("not a value")


def test_a_value_with_a_control_character_is_refused() -> None:
    why = select_value(select({"name": "B"}), [{"name": "B", "id": "a\nb"}])[1]
    assert why is not None and why.endswith("'id' holds a control character")


# --- what the file may say ---------------------------------------------------------------


def http(before: list[dict[str, Any]], **last: Any) -> str:
    case = {"before": before, "method": "GET", "path": "/x", "status": 200, **last}
    return f"- name: c\n  item: 1\n  http: {json.dumps(case)}\n"


LIST = {"method": "GET", "path": "/api/components"}


def picks(bind: str, **where: Any) -> dict[str, Any]:
    return {**LIST, "select": {"where": where or {"name": "Bracket"}, "field": "id", "as": bind}}


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (http([picks("Bad")]), "as"),
        (http([picks("1x")]), "as"),
        (http([picks("a"), picks("a")]), "step 2 binds 'a' a second time"),
        (http([picks("step1")]), "collides with the {{stepN.id}} names"),
        (http([LIST, picks("a")], path="/{{b}}"), "step 3 uses {{b}}, which no earlier step binds"),
        (
            http([{**LIST, "path": "/c/{{a}}"}, picks("a")]),
            "step 1 uses {{a}}, which no earlier step binds",
        ),
        (http([picks("a")], body={"x": "id-{{a}}"}), "a bound value must be a whole body value"),
        (http([picks("a")], json={"id": "{{a}}"}), "json uses {{a}}"),
        (http([{**LIST, "select": {"where": {}, "field": "id", "as": "a"}}]), "where"),
        (http([picks("a", name={"en": "B"})]), "where.name must be a literal value"),
        (http([], select={"where": {"a": 1}, "field": "id", "as": "a"}), "select"),
    ],
)
def test_a_select_the_rules_forbid_is_refused(text: str, error: str) -> None:
    with pytest.raises(CaseError, match=re.escape(error)):
        cases(text)


def test_a_binding_reads_the_same_quoted_or_not() -> None:
    text = (
        "- name: c\n  item: 1\n  http:\n    before:\n"
        "      - {method: GET, path: /a, select: {where: {name: B}, field: id, as: b_id}}\n"
        "    method: POST\n    path: /a/{{b_id}}\n    body: {component_id: {{b_id}}}\n"
        "    status: 200\n"
    )
    http_case = cases(text)[0].http
    assert http_case is not None
    assert (http_case.path, http_case.body) == ("/a/{{b_id}}", {"component_id": "{{b_id}}"})


# --- substitution ------------------------------------------------------------------------


@pytest.mark.parametrize("value", [7, "t7"])
def test_a_binding_in_a_body_keeps_its_json_type(value: Any) -> None:
    assert fill({"id": "{{a}}", "n": ["{{a}}"]}, {}, bound={"a": value}) == {
        "id": value,
        "n": [value],
    }


def test_a_binding_in_a_path_is_one_percent_encoded_segment() -> None:
    assert fill("/c/{{a}}/x", {}, in_path=True, bound={"a": "../items?x=1#f g"}) == (
        "/c/..%2Fitems%3Fx%3D1%23f%20g/x"
    )
    assert fill("/c/{{a}}", {}, in_path=True, bound={"a": 7}) == "/c/7"


def test_step_ids_against_an_object_response_are_unchanged() -> None:
    assert fill({"id": "{{step1.id}}", "s": "n-{{step1.id}}"}, {1: 5}) == {"id": 5, "s": "n-5"}
    assert fill("/t/{{step1.id}}", {1: "a b"}, in_path=True) == "/t/a%20b"


# --- end to end, against the fake app ----------------------------------------------------

BRACKET = """\
- name: the Bracket's threshold can be patched
  item: 1
  http:
    before:
      - {method: POST, path: /api/components, body: {name: Lens, threshold_mm: 3.0}}
      - {method: POST, path: /api/components, body: {name: Bracket, threshold_mm: 10.0}}
      - method: GET
        path: /api/components
        select: {where: {name: Bracket}, field: id, as: bracket_id}
      - {method: POST, path: /api/echo, body: {component_id: {{bracket_id}}}}
    method: PATCH
    path: /api/components/{{bracket_id}}
    body: {threshold_mm: 15.0}
    status: 200
    json: {id: 2, name: Bracket, threshold_mm: 15.0}
"""


@pytest.mark.integration
def test_a_case_selects_the_bracket_by_name_and_patches_it(tmp_path: Path) -> None:
    start = app("serve", tmp_path / "pids")
    result = run(tmp_path, cases(BRACKET), start=start)
    assert result.status is GateStatus.PASSED, result.excerpt
    again = run(tmp_path, cases(BRACKET), start=start, log="again.log")
    assert again.status is GateStatus.PASSED, again.excerpt  # T96: a fresh database each run


@pytest.mark.integration
def test_the_case_fails_cleanly_when_no_bracket_exists(tmp_path: Path) -> None:
    no_bracket = BRACKET.replace("name: Bracket, threshold_mm: 10.0", "name: Spring")
    result = run(tmp_path, cases(no_bracket), start=app("serve", tmp_path / "pids"))
    assert result.status is GateStatus.FAILED
    assert (
        'GET /api/components (step 3): select where {"name": "Bracket"} matched 0 elements,'
        " not exactly 1" in result.excerpt
    )


ROUTE = """\
- name: a bound slash stays in its segment
  item: 1
  http:
    before:
      - {method: POST, path: /api/things, body: {name: evil, slug: "SLUG"}}
      - method: GET
        path: /api/things
        select: {where: {name: evil}, field: slug, as: slug}
    method: GET
    path: /api/things/{{slug}}
    status: 404
    json: {path: "/api/things/..%2F..%2Fitems%3Fx%3D1%23f%20g"}
"""


@pytest.mark.integration
def test_a_bound_slash_cannot_change_the_route(tmp_path: Path) -> None:
    found = cases(ROUTE.replace("SLUG", "../../items?x=1#f g"))
    result = run(tmp_path, found, start=app("serve", tmp_path / "pids"))
    assert result.status is GateStatus.PASSED, result.excerpt  # not /api/items' 200


@pytest.mark.integration
def test_a_bound_control_character_is_refused_before_any_request(tmp_path: Path) -> None:
    found = cases(ROUTE.replace("SLUG", "a\\u0007b"))
    result = run(tmp_path, found, start=app("serve", tmp_path / "pids"))
    assert result.status is GateStatus.FAILED
    assert "(step 2): select where" in result.excerpt and "control character" in result.excerpt


@pytest.mark.integration
def test_a_binding_never_reaches_a_command_argument_list(tmp_path: Path) -> None:
    command = {"argv": [PYTHON, "-c", "import sys; print(sys.argv[1])", "{{bracket_id}}"],
               "stdout": "{{bracket_id}}"}  # fmt: skip
    text = BRACKET + f"- name: cli\n  item: 2\n  command: {json.dumps(command)}\n"
    found = parse_cases(f"ticket: T01\ncases:\n{text}", "T01")
    result = run(tmp_path, found, start=app("serve", tmp_path / "pids"), allowed=[COMMAND])
    assert result.status is GateStatus.PASSED, result.excerpt  # printed literally
