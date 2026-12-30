import pytest

from spoolhq.services.uispec import (
    UiSpec,
    UnknownScreenError,
    check_references,
    parse_ui_spec,
    select,
    shared_text,
)
from tests.conftest import FIXTURES_DIR

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
SHARED = EXAMPLE[EXAMPLE.index("## Shell") : EXAMPLE.index("## Screen: loans")]
LOANS = EXAMPLE[EXAMPLE.index("## Screen: loans") : EXAMPLE.index("## Screen: readers")]
REMINDERS = EXAMPLE[EXAMPLE.index("## Screen: reminders") :]
FOLDER = "docs/ui/references"
IMAGES = [f"{FOLDER}/loans.png", f"{FOLDER}/reminders.png"]
NO_IMAGE = ("no-reference", 38, "screen 'readers', line 38: has no reference image")


def parsed(text: str) -> UiSpec:
    spec = parse_ui_spec(text).spec
    assert spec is not None
    return spec


def checked(spec: UiSpec, images: list[str]) -> list[tuple[str, int, str]]:
    return [(p.code, p.line, p.message) for p in check_references(spec, images)]


def test_a_ticket_gets_the_shared_sections_and_its_screen_only() -> None:
    selected = select(parsed(EXAMPLE), ["reminders"])
    assert selected == SHARED + REMINDERS
    assert "LoansPage" not in selected
    assert "ReadersPage" not in selected
    assert shared_text(parsed(EXAMPLE)) == SHARED


def test_screens_come_in_the_files_order() -> None:
    selected = select(parsed(EXAMPLE), ["reminders", "loans"])
    assert selected == SHARED + LOANS + REMINDERS


def test_no_ids_select_nothing() -> None:
    assert select(parsed(EXAMPLE), []) == ""


def test_an_unknown_id_lists_the_known_ones() -> None:
    with pytest.raises(UnknownScreenError) as error:
        select(parsed(EXAMPLE), ["reminder", "readers"])
    assert str(error.value) == (
        "unknown screen 'reminder'; the spec has: loans, readers, reminders"
    )


def test_a_task_without_a_ui_has_nothing_to_select() -> None:
    spec = parsed("## No UI\nA tool.\n")
    assert (shared_text(spec), select(spec, [])) == ("", "")
    with pytest.raises(UnknownScreenError, match="no screens"):
        select(spec, ["reminders"])


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_selected_text_keeps_its_line_endings(newline: str) -> None:
    text = "\ufeff" + EXAMPLE.replace("\n", newline)
    assert select(parsed(text), ["reminders"]) == (SHARED + REMINDERS).replace("\n", newline)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_a_last_section_without_a_line_ending_gets_one_before_the_next(newline: str) -> None:
    # The shared section stands last in the file, and first in the selection.
    text = (REMINDERS.replace("from: loans\n", "") + "## Shell\nstatus: new\n\nA header.").replace(
        "\n", newline
    )
    reminders = text[: text.index("## Shell")]
    selected = select(parsed(text), ["reminders"])
    assert (
        selected == f"## Shell{newline}status: new{newline}{newline}A header.{newline}" + reminders
    )


def test_references_that_all_exist() -> None:
    assert checked(parsed(EXAMPLE), IMAGES) == [NO_IMAGE]


def test_a_missing_reference_is_an_error() -> None:
    problems = check_references(parsed(EXAMPLE), IMAGES[:1])
    assert [(p.code, p.level) for p in problems] == [
        ("no-reference", "note"),
        ("missing-image", "error"),
    ]
    assert (problems[1].line, problems[1].message) == (
        48,
        f"screen 'reminders', line 48: the reference '{IMAGES[1]}' doesn't exist",
    )


def test_a_reference_that_differs_in_case_names_the_right_file() -> None:
    message = (
        f"screen 'reminders', line 48: the reference '{IMAGES[1]}' doesn't exist; "
        f"the file is called '{FOLDER}/Reminders.PNG'"
    )
    assert checked(parsed(EXAMPLE), [IMAGES[0], f"{FOLDER}/Reminders.PNG"]) == [
        NO_IMAGE,
        ("missing-image", 48, message),
    ]


def test_an_unused_image_is_a_note() -> None:
    problems = check_references(parsed(EXAMPLE), [*IMAGES, "docs/ui/references/old.png"])
    assert [(p.code, p.level, p.line, p.message) for p in problems] == [
        ("unused-image", "note", 1, f"no screen uses the image '{FOLDER}/old.png'"),
        ("no-reference", "note", 38, NO_IMAGE[2]),
    ]


def test_screens_may_share_an_image() -> None:
    text = EXAMPLE.replace("reference: none", f"reference: {IMAGES[1]} (current)")
    assert checked(parsed(text), IMAGES) == []


def test_a_name_with_spaces_and_brackets() -> None:
    text = EXAMPLE.replace(f"{IMAGES[1]} (target)", "docs/home (old).png (target)")
    spec = parsed(text)
    assert [(r.path, r.mark) for r in spec.screens[2].references] == [
        ("docs/home (old).png", "target")
    ]
    assert checked(spec, [IMAGES[0], "docs/home (old).png"]) == [NO_IMAGE]
