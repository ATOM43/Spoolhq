"""What changed from one spec to the next, one case per kind of change (T111)."""

from collections.abc import Collection
from pathlib import Path

import pytest

from spoolhq.services.uispec import Change, UiSpec, compare_specs, parse_ui_spec
from tests.conftest import FIXTURES_DIR

EXAMPLE = (Path(FIXTURES_DIR) / "uispec" / "example.md").read_text("utf-8")
SHELL = "frontend/src/app/AppShell.tsx"
READERS = "frontend/src/pages/readers/ui/ReadersPage.tsx"
READERS_SCREEN = EXAMPLE[
    EXAMPLE.index("## Screen: readers") : EXAMPLE.index("## Screen: reminders")
]
BUILT = "status: existing\nsource: reminders.tsx\nreference: none"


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
        (READERS_SCREEN, "", "screen 'readers' (route /readers) is gone"),
        (
            READERS_SCREEN,
            READERS_SCREEN
            + READERS_SCREEN.replace("Screen: readers", "Screen: more").replace(
                "/readers\n", "/m\n"
            ),
            "screen 'more' is there for the first time",
        ),
        ("/readers\n", "/diff\n", "screen 'readers' has the route /diff now, was /readers"),
        (
            "status: new\nfrom: loans\nreference: docs/ui/references/reminders.png (target)",
            BUILT,
            "screen 'reminders' has been built since",
        ),
        (
            f"source: {READERS}",
            f"source: b.tsx\nsource: {SHELL}",
            f"screen 'readers' has other source files, added: 'b.tsx', '{SHELL}'; "
            f"no longer listed: '{READERS}'",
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
    gone = EXAMPLE.replace(READERS_SCREEN, "")
    text = f"screen 'readers' (route /readers) is gone, its source file '{READERS}' is still there"
    assert changes(gone, [READERS], ["/other", "are"]) == [Change(text, unexplained=True)]
    for route in ("/readers", "readers"):
        assert changes(gone, [READERS], [route]) == [Change(text)]
    # A planned screen has no file, so it may go.
    planned = EXAMPLE[: EXAMPLE.index("## Screen: reminders")]
    assert [change.unexplained for change in changes(planned, [READERS, SHELL])] == [False]


def test_a_nested_route_covers_the_whole_one() -> None:
    long = EXAMPLE.replace("/readers\n", "/p/:id/readers\n")
    gone = parsed(EXAMPLE.replace(READERS_SCREEN, ""))
    [change] = compare_specs(parsed(long), gone, [READERS], ["readers"])
    assert not change.unexplained
    dialog = parsed(EXAMPLE.replace("route: /readers\n", "route: none\n"))
    [change] = compare_specs(dialog, gone, [READERS], ["/readers"])
    assert change.unexplained and "(route none)" in change.text
