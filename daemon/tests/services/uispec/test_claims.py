"""What a spec says about the code, against the files that exist (T111)."""

import pytest

from spoolhq.services.uispec import (
    UiSpec,
    check_routes,
    check_sources,
    parse_ui_spec,
    route_parts,
)
from tests.conftest import FIXTURES_DIR

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
SHELL = "frontend/src/app/AppShell.tsx"
LOANS = "frontend/src/pages/loans/ui/LoansPage.tsx"
READERS = "frontend/src/pages/readers/ui/ReadersPage.tsx"


def parsed(text: str = EXAMPLE) -> UiSpec:
    spec = parse_ui_spec(text).spec
    assert spec is not None
    return spec


def test_sources_must_be_among_the_files() -> None:
    assert check_sources(parsed(), [SHELL, LOANS, READERS, "README.md"]) == []
    problems = check_sources(parsed(), [LOANS, READERS.replace("Page", "page")])
    assert [(p.code, p.level, p.line, p.message) for p in problems] == [
        (
            "missing-source-file",
            "error",
            5,
            f"Shell, line 5: the source '{SHELL}' is not a tracked file (a link doesn't count)",
        ),
        (
            "missing-source-file",
            "error",
            41,
            f"screen 'readers', line 41: the source '{READERS}' is not a tracked file (a link "
            f"doesn't count); the file is called '{READERS.replace('Page', 'page')}'",
        ),
    ]


def test_no_ui_has_no_sources() -> None:
    assert check_sources(parsed("## No UI\nA tool.\n"), []) == []


@pytest.mark.parametrize(
    ("route", "part"),
    [
        ("/readers", "readers"),
        ("/projects/:id/runs", "runs"),
        ("/p/:id", "p"),
        ("/a.*b/[slug]/{id}/<int:pk>/$id/*", "a.*b"),
        ("/", None),
        ("/:org/:id", None),
        ("none", None),
    ],
)
def test_the_part_of_a_route_to_look_for(route: str, part: str | None) -> None:
    spec = parsed(EXAMPLE.replace("route: /readers", f"route: {route}"))
    assert route_parts(spec).get("readers") == part
    assert "reminders" not in route_parts(spec)  # new: nothing to find yet


def test_a_route_that_was_not_found_is_a_note() -> None:
    assert check_routes(parsed(), {"loans", "readers"}) == []
    [problem] = check_routes(parsed(), {"loans"})
    assert (problem.code, problem.level, problem.line) == ("route-not-found", "note", 38)
    assert problem.message == (
        "screen 'readers', line 38: no UI file mentions 'readers' of the route '/readers'"
    )
