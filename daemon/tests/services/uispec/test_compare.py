"""What changed from one spec to the next, one case per kind of change (T111)."""

from collections.abc import Collection
from pathlib import Path

import pytest

from spoolhq.services.uispec import Change, UiSpec, compare_specs, parse_ui_spec
from tests.conftest import FIXTURES_DIR

EXAMPLE = (Path(FIXTURES_DIR) / "uispec" / "example.md").read_text("utf-8")
SHELL = "frontend/src/app/AppShell.tsx"
COMPARE = "frontend/src/pages/compare/ui/ComparePage.tsx"
COMPARE_SCREEN = EXAMPLE[EXAMPLE.index("## Screen: compare") : EXAMPLE.index("## Screen: demands")]
BUILT = "status: existing\nsource: demands.tsx\nreference: none"


def parsed(text: str) -> UiSpec:
    spec = parse_ui_spec(text).spec
    assert spec is not None, parse_ui_spec(text).problems
    return spec


def changes(new: str, files: Collection[str] = (), why: Collection[str] = ()) -> list[Change]:
    return list(compare_specs(parsed(EXAMPLE), parsed(new), files, why))


@pytest.mark.parametrize(
    ("old", "new", "text"),
    [
        ("Left navigation", "Another text", None),
        (COMPARE_SCREEN, "", "screen 'compare' (route /compare) is gone"),
        (
            COMPARE_SCREEN,
            COMPARE_SCREEN
            + COMPARE_SCREEN.replace("Screen: compare", "Screen: more").replace(
                "/compare\n", "/m\n"
            ),
            "screen 'more' is there for the first time",
        ),
        ("/compare\n", "/diff\n", "screen 'compare' has the route /diff now, was /compare"),
        (
            "status: new\nfrom: revisions\nreference: docs/ui/references/demands.png (target)",
            BUILT,
            "screen 'demands' has been built since",
        ),
        (
            f"source: {COMPARE}",
            f"source: b.tsx\nsource: {SHELL}",
            f"screen 'compare' has other source files, added: 'b.tsx', '{SHELL}'; "
            f"no longer listed: '{COMPARE}'",
        ),
        (
            f"source: {SHELL}\n",
            f"source: {SHELL}\nsource: b.tsx\n",
            "the shell has other source files, added: 'b.tsx'",
        ),
        (
            f"status: changed\nsource: {SHELL}",
            f"status: existing\nsource: {SHELL}",
            "the shell is existing now, was changed",
        ),
    ],
)
def test_each_kind_of_change(old: str, new: str, text: str | None) -> None:
    assert old in EXAMPLE
    found = changes(EXAMPLE.replace(old, new))
    assert found == ([Change(text)] if text else [])


def test_a_gone_screen_whose_file_is_there_needs_a_reason() -> None:
    gone = EXAMPLE.replace(COMPARE_SCREEN, "")
    text = f"screen 'compare' (route /compare) is gone, its source file '{COMPARE}' is still there"
    assert changes(gone, [COMPARE], ["/other", "are"]) == [Change(text, unexplained=True)]
    for route in ("/compare", "compare"):
        assert changes(gone, [COMPARE], [route]) == [Change(text)]
    # A planned screen has no file, so it may go.
    planned = EXAMPLE[: EXAMPLE.index("## Screen: demands")]
    assert [change.unexplained for change in changes(planned, [COMPARE, SHELL])] == [False]


def test_a_nested_route_covers_the_whole_one() -> None:
    long = EXAMPLE.replace("/compare\n", "/p/:id/compare\n")
    gone = parsed(EXAMPLE.replace(COMPARE_SCREEN, ""))
    [change] = compare_specs(parsed(long), gone, [COMPARE], ["compare"])
    assert not change.unexplained
    dialog = parsed(EXAMPLE.replace("route: /compare\n", "route: none\n"))
    [change] = compare_specs(dialog, gone, [COMPARE], ["/compare"])
    assert change.unexplained and "(route none)" in change.text
