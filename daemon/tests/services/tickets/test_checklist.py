"""The "Done when" items the reviewer gets, from `parse_done_when`."""

import pytest

from spoolhq.services.tickets import parse_done_when, replace_item


def texts(body: str) -> tuple[str, ...]:
    return tuple(item.text for item in parse_done_when(body)[0])


def test_open_and_checked_items_keep_their_text() -> None:
    body = "## Done when\n- [ ] `parse_slug` exists in `slugs.py`\n- [x] `just test` passes\n"
    assert texts(body) == ("`parse_slug` exists in `slugs.py`", "`just test` passes")
    assert [item.checked for item in parse_done_when(body)[0]] == [False, True]


def test_no_heading_gives_no_items() -> None:
    assert texts("## Scope\n- [ ] not an item\n") == ()


def test_the_section_ends_at_the_next_heading() -> None:
    body = "## Done when\n- [ ] one\n\n## Notes\n- [ ] not an item\n"
    assert texts(body) == ("one",)


def test_replacing_an_items_text_keeps_every_other_byte() -> None:
    body = "# T\n\n## Done when\n- [ ] one\n* [x] two <!-- check: test -->\n\n## Notes\nx\n"
    changed = replace_item(body, 2, "2")
    assert changed == body.replace("] two ", "] 2 ")
    assert replace_item(changed, 2, "two") == body


@pytest.mark.parametrize(
    ("item", "text"),
    [
        ("- [ ] one\ntwo\n  three", "one\ntwo\n  three"),
        ("- [ ] links to:\n  - /a\n  - /b", "links to:\n  - /a\n  - /b"),
        ("- [ ] one\n\n  still one", "one\n\n  still one"),
        ("- [ ] shows\n  ```\nx\n\n  ```", "shows\n  ```\nx\n\n  ```"),
    ],
)
@pytest.mark.parametrize(
    "after",
    [
        "- [ ] next",
        "\n- [ ] next",
        "- plain",
        "\nA paragraph.",
        "> quote",
        "---",
        "## Notes",
        "  - [ ] n",
    ],
)
def test_an_item_is_replaced_whole_and_nothing_after_it_is(
    item: str, text: str, after: str
) -> None:
    body = f"## Done when\n{item}\n{after}\n"
    assert parse_done_when(body)[0][0].text == text
    assert replace_item(body, 1, "new") == f"## Done when\n- [ ] new\n{after}\n"


@pytest.mark.parametrize(
    "item",
    ["- [x] one <!-- check: diff -->\ntwo", "- [x] one\ntwo <!-- check: diff -->"],
)
def test_a_wrapped_items_marker_is_kept_whichever_line_it_is_on(item: str) -> None:
    body = f"## Done when\r\n{item}\n".replace("\n", "\r\n").replace("\r\r", "\r")
    [found] = parse_done_when(body)[0]
    assert (found.text, found.check) == ("one\ntwo", "diff")
    assert replace_item(body, 1, "new") == ("## Done when\r\n- [x] new <!-- check: diff -->\r\n")


def test_a_nested_checkbox_is_an_item_of_its_own() -> None:
    body = "## Done when\n- [ ] one\n  goes on\n  - [x] nested\n    too\n- [ ] last\n"
    assert texts(body) == ("one\n  goes on", "nested\n    too", "last")
