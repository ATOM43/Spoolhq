"""Every declared route, query parameter and command is in an item (T134)."""

import pytest

from spoolhq.services.planner.interface_items import untested_interface


@pytest.mark.parametrize(
    ("line", "items", "found"),
    [
        (
            "GET /api/demands?project=&status=&result=pass|fail → 200 [{id, status}]",
            [
                "GET /api/demands?result=fail returns 2 rows",
                "GET /api/demands?project=Bracket returns 3 rows",
            ],
            ["no item uses status= of GET /api/demands"],
        ),
        (
            "GET /api/projects/{project} → adds open_demand_id",
            ["The project's open_demand_id is 4"],
            ["no item names GET /api/projects/{project}"],
        ),
        (
            "GET /api/projects/{project}/revisions/{revision}",
            ["GET /api/projects/Bracket/revisions/rev1 returns 200"],
            [],
        ),
        (
            "GET /api/items and GET /api/items/{id} → 404",
            ["GET /api/other returns 404"],
            ["no item names GET /api/items", "no item names GET /api/items/{id}"],
        ),
        ("`GET /api/items` and `GET /api/items/{id}` → 404", ["`GET /api/items/7`, then"], [
            "no item names GET /api/items"
        ]),
        # The other method, a longer path and what stands after the arrow declare nothing.
        ("GET /a → then POST /b", ["POST /a", "GET /a/1"], ["no item names GET /a"]),
        ("POST /a/ {name} → 201", ["(`POST /a`) returns 201."], []),
        ("GET /a/:id -> 200", ["GET /a/{id} returns 404 for an unknown id"], []),
        ("GET /a[?page=&size=] → 200", ["GET /a?page=2 returns 1 row"], [
            "no item uses size= of GET /a"
        ]),
        ("GET /a?state={open|late} → 200", ["GET /a?my_state=1", "last-state=2"], [
            "no item uses state= of GET /a"
        ]),
        ("`uv run lib import <dir>` → prints \"imported N\"", ["`uv run lib import x`"], []),
        ("uv run lib import <dir> → prints", ["`uv run lib export x`"], [
            'no item names "uv run lib import"'
        ]),
        ("uv run lib list [--late] → prints", ["`uv run lib list-all`"], [
            'no item names "uv run lib list"'
        ]),
        ("No external interface.", ["x"], []),
        ("The `Loan` model", ["x"], []),
    ],
)  # fmt: skip
def test_what_no_item_names(line: str, items: list[str], found: list[str]) -> None:
    assert untested_interface([line], items) == found


def test_a_route_declared_twice_is_named_once() -> None:
    assert untested_interface(["GET /a → 200", "GET /a → 404"], []) == ["no item names GET /a"]
