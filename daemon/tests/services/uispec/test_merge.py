"""A feature's sections in the approved spec: what it doesn't change stays byte for byte."""

import pytest

from spoolhq.services.uispec import (
    Merged,
    UiSpec,
    changed_parts,
    keep_unchanged,
    merge_spec,
    narrowed,
    parse_ui_spec,
    section_ids,
    split_spec,
)
from spoolhq.services.uispec.model import MAX_SHARED_CHARS
from tests.conftest import FIXTURES_DIR

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
NAMES = ["Shell", "Tokens", "Components", "Flows", "Assumptions"]
IDS = ["loans", "readers", "reminders"]
FINES = "## Screen: fines\nroute: /fines\nstatus: new\nfrom: loans\nreference: none\n\nA list.\n"


def parsed(text: str, *reachable: str) -> UiSpec:
    found = parse_ui_spec(text, reachable=reachable)
    assert found.spec is not None, [p.message for p in found.problems]
    return found.spec


def merge(answer: str, present: str = EXAMPLE, **kwargs: object) -> Merged:
    return merge_spec(parsed(present), answer, **kwargs)  # type: ignore[arg-type]


def section(heading: str, text: str = EXAMPLE) -> str:
    """The section with its heading, up to the next one."""
    start = text.index(f"## {heading}")
    end = text.find("\n## ", start)
    return text[start:] if end < 0 else text[start : end + 1]


def screen(screen_id: str, last: str = "Other.") -> str:
    return (
        f"## Screen: {screen_id}\nroute: /{screen_id}\nstatus: changed\nsource: x.tsx\n"
        f"reference: none\n\n### Today\nA.\n\n### Change\n{last}\n"
    )


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("name", NAMES[:4])
def test_one_shared_section_alone(name: str, newline: str) -> None:
    present = EXAMPLE.replace("\n", newline)
    fields = "status: changed\nsource: y.tsx\n\n### Today\nA.\n\n### Change\nB.\n"
    new = f"## {name}\n{fields if name == 'Shell' else 'Other.'}"

    merged = merge(new, present)

    old = section(name, present)
    wanted = new.rstrip().replace("\n", newline) + newline * 2
    assert merged.text == present.replace(old, wanted)
    assert (merged.screens, merged.shell, merged.errors) == ((), name == "Shell", ())
    parsed(merged.text)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("screen_id", IDS)
def test_a_changed_screen_first_in_the_middle_and_last(screen_id: str, newline: str) -> None:
    present = EXAMPLE.replace("\n", newline)
    old = section(f"Screen: {screen_id}", present)
    ending = old[len(old.rstrip()) :]

    merged = merge(screen(screen_id), present)

    new = screen(screen_id).rstrip().replace("\n", newline) + ending
    assert merged.text == present.replace(old, new)
    assert merged.screens == (screen_id,) and merged.errors == ()


@pytest.mark.parametrize("present", [EXAMPLE, EXAMPLE.rstrip("\n")], ids=["ending", "none"])
def test_a_new_screen_goes_to_the_end(present: str) -> None:
    merged = merge(FINES, present)
    assert merged.text == f"{EXAMPLE}\n{FINES}"  # with a blank line between them
    assert parsed(merged.text, "fines").screens[-1].id == "fines"


def test_a_last_screen_without_a_line_ending_stays_as_it_is() -> None:
    merged = merge(screen("loans"), EXAMPLE.rstrip("\n"))
    assert merged.text.endswith(section("Screen: reminders").rstrip("\n"))


def test_a_shared_section_that_wasnt_there() -> None:
    present = EXAMPLE.replace(section("Flows"), "")
    merged = merge("## Flows\nA leads to B.\n", present)
    spec = parsed(merged.text)
    assert [s.name for s in spec.shared].count("Flows") == 1
    assert merged.text.replace("## Flows\nA leads to B.\n\n", "") == present


def test_a_heading_inside_a_code_block_is_text() -> None:
    fenced = screen("readers", "```\n## Screen: loans\n```")
    merged = merge(fenced)
    assert section_ids(fenced) == (("readers",), False)
    assert merged.text == EXAMPLE.replace(section("Screen: readers"), fenced + "\n")


def test_a_code_block_that_is_never_closed() -> None:
    merged = merge("## Screen: readers\n```\nx\n")
    assert "a code block in the answer is never closed" in merged.errors


# --- a screen that is gone --------------------------------------------------------------


def test_a_gone_screen_and_the_from_lines_that_name_it() -> None:
    merged = merge("", again=["loans"], gone=["loans"])
    assert merged.errors == ()
    wanted = EXAMPLE.replace(section("Screen: loans"), "").replace("from: loans\n", "")
    assert merged.text == wanted
    assert [s.id for s in parsed(merged.text).screens] == ["readers", "reminders"]


def test_only_the_line_that_names_it_goes() -> None:
    present = EXAMPLE.replace("from: loans\n", "from: loans\nfrom: readers\n")
    merged = merge("", present, again=["loans"], gone=["loans"])
    assert "from: readers\n" in merged.text and "from: loans\n" not in merged.text


# --- errors -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "again", "gone", "error"),
    [
        (screen("loans").replace("changed", "existing"), [], [], "'loans'"),
        (screen("loans").replace("changed", "new"), [], [], "'loans'"),
        (FINES, ["readers"], [], "screen 'readers': is in <write_again>"),
        (screen("loans") + "\n" + screen("loans"), [], [], "'loans': is in the answer more than"),
        (screen("loans"), ["loans"], ["loans"], "'loans'"),
    ],
    ids=["existing", "new", "not-answered", "twice", "answered-and-gone"],
)
def test_what_the_format_cant_see(
    answer: str, again: list[str], gone: list[str], error: str
) -> None:
    errors = merge(answer, again=again, gone=gone).errors
    assert len(errors) == 1 and error in errors[0]


def test_an_existing_screen_is_fine_when_it_has_to_be_written_again() -> None:
    answer = section("Screen: readers").replace("readers/ui/", "readers/")
    assert merge(answer, again=["readers"]).errors == ()


def test_the_shell_has_to_be_written_again() -> None:
    [error] = merge(FINES, shell_again=True).errors
    assert error.startswith("Shell: is in <write_again>")


# --- assumptions ------------------------------------------------------------------------


def assumptions(present: str, added: str) -> tuple[str, Merged]:
    merged = merge(f"## Assumptions\n{added}", present)
    return section("Assumptions", merged.text), merged


def test_new_assumptions_go_below_the_present_ones() -> None:
    text, merged = assumptions(EXAMPLE, "- One a day.\n- Two\n  lines.\n")
    assert text == (
        "## Assumptions\n- Only one branch is open at a time.\n- One a day.\n- Two\n  lines.\n\n"
    )
    assert (merged.assumptions, merged.dropped) == (2, 0)


@pytest.mark.parametrize("none", ["None.\n", "- none\n"])
def test_none_is_replaced(none: str) -> None:
    present = EXAMPLE.replace("- Only one branch is open at a time.\n", none)
    text, merged = assumptions(present, "- One a day.\n")
    assert text == "## Assumptions\n- One a day.\n\n" and merged.assumptions == 1


def test_an_answer_of_none_changes_nothing() -> None:
    _, merged = assumptions(EXAMPLE, "None.\n")
    assert (merged.text, merged.assumptions) == (EXAMPLE, 0)


def test_there_were_none_before() -> None:
    present = EXAMPLE.replace(section("Assumptions"), "")
    text, merged = assumptions(present, "- One a day.\n")
    assert text.startswith("## Assumptions\n- One a day.\n") and merged.assumptions == 1


def test_over_the_limit_the_oldest_go() -> None:
    shared = sum(len(section(name)) for name in NAMES)
    old = [f"- Old {n}: {'x' * 480}.\n" for n in range((MAX_SHARED_CHARS - shared) // 490)]
    present = EXAMPLE.replace("- Only one branch is open at a time.\n", "".join(old))

    text, merged = assumptions(present, f"- New: {'y' * 900}.\n")

    assert merged.dropped >= 1 and merged.assumptions == 1
    assert old[merged.dropped - 1] not in text and old[merged.dropped] in text
    assert "- New:" in text
    parsed(merged.text)  # within the limit


# --- what one feature touches --------------------------------------------------------------


def test_changed_parts() -> None:
    present = parsed(EXAMPLE)
    assert changed_parts(present, parsed(EXAMPLE.replace("\n", "\r\n"))) == ((), False)
    spec = parsed(merge(f"{screen('readers')}\n{FINES}").text, "fines")
    assert changed_parts(present, spec) == (("readers", "fines"), False)
    other = EXAMPLE.replace("a new entry, Reminders", "another entry")
    assert changed_parts(present, parsed(other)) == ((), True)


def test_only_the_features_part_has_work() -> None:
    spec = narrowed(parsed(EXAMPLE), ["reminders"], False)
    assert [s.status for s in spec.screens] == ["existing", "existing", "new"]
    assert spec.shell is not None and spec.shell.status == "existing"
    shell = narrowed(parsed(EXAMPLE), [], True).shell
    assert shell is not None and shell.status == "changed"


def test_a_file_whose_sections_say_the_same_stays_as_it_is() -> None:
    before = {p: f"{t}\n\n" for p, t in split_spec(parsed(EXAMPLE), {}).items()}
    after = keep_unchanged(split_spec(parsed(merge(screen("readers")).text), {}), before)
    # ``spec.md`` lists every screen with its status.
    changed = {path for path, text in after.items() if before[path] != text}
    assert changed == {"docs/ui/screens/readers.md", "docs/ui/spec.md"}
