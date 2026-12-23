"""The block resolver's answer (T95): parsing, the limits, and the allowlist by path and
by section. Everything here is a pure function of untrusted text."""

import json
from typing import Any

import pytest

from spoolhq.services.gates import CaseFile, gate_checked, parse_case_file
from spoolhq.services.gates.runner import GateRun
from spoolhq.services.runloop.resolver_answer import (
    Answer,
    Proposal,
    RefusedResolution,
    apply_resolved,
    ignored,
    outside_allowlist,
    parse_answer,
    propose,
)
from spoolhq.services.tickets import parse_done_when
from tests.services.runloop.conftest import PASSING

FILE = "tests/acceptance/T01.yaml"
TICKET = """\
## Scope
Add `hello()`.

## Interface
- `hello() -> str`

## Done when
- [ ] Greets everyone, and says bye <!-- check: test -->
- [ ] A test covers hello

## Notes
None.
"""
CASES = """\
ticket: T01
items:
- {item: 1, assertions: [greets everyone, says bye]}
- {item: 2, assertions: [a test covers hello]}
cases:
- {name: greets, item: 1, asserts: [1], http: {method: GET, path: /hello, status: 200}}
- {name: bye, item: 1, asserts: [2], http: {method: GET, path: /bye, status: 200}}
- {name: covered, item: 2, asserts: [1], command: {argv: [just, test], stdout: ok}}
"""


def block(**answer: Any) -> str:
    return f"Thinking.\n<resolution>{json.dumps({'reason': 'why', **answer})}</resolution>"


def item(number: int = 1, text: str = "Greets known people, and says bye", n: int = 2) -> Any:
    return {"item": number, "text": text, "assertions": [f"claim {i}" for i in range(n)]}


def edit(**fields: Any) -> str:
    return block(action="item_edit", items=[item(**fields)])


def case_edit(*cases: Any) -> str:
    return block(action="case_edit", cases=list(cases))


def proposed(text: str, file: str | None = CASES) -> Proposal:
    return propose(parse_answer(text), "T01", TICKET, file, commands=["just test"], exact=[])


# --- parsing --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("I would change item 1 to say less.", "no <resolution> block"),
        ("<resolution>change item 1</resolution>", "not valid JSON"),
        ("<resolution>[1]</resolution>", "invalid"),
        # An id of its own: pytest puts it in an environment variable, which Windows caps.
        pytest.param(
            "<resolution>" + "[" * 100_000 + "</resolution>", "not valid JSON", id="nested too deep"
        ),
        (block(action="approve"), "action"),
        (block(action="note"), "must carry only its own change"),
        (block(action="decline", note="x"), "must carry only its own change"),
        (block(action="note", note="x", items=[item()]), "must carry only its own change"),
        (edit(text="ok\n\n## Scope\nAnything"), "text"),
        (edit(text="ok\n"), "text"),
        (edit(text=" "), "text"),
    ],
)
def test_an_answer_that_is_not_one_structured_change_is_refused(text: str, why: str) -> None:
    with pytest.raises(RefusedResolution, match=why):
        parse_answer(text)


@pytest.mark.parametrize(
    "key",
    ["files", "patch", "settings", "gates", "limits", "scope", "interface", "review", "items_met"],
)
def test_an_answer_naming_anything_else_is_refused_by_name(key: str) -> None:
    with pytest.raises(RefusedResolution, match=f"outside the allowlist: {key}"):
        parse_answer(block(action="decline", **{key: "x"}))


def test_a_stated_verdict_is_ignored_and_recorded() -> None:
    answer = parse_answer(block(action="decline", verdict="approve"))
    assert answer.action == "decline"
    assert ignored(answer) == ['the resolver stated a verdict ("approve"); it has no say in that']
    assert ignored(parse_answer(block(action="decline"))) == []


# --- the limits -----------------------------------------------------------------------


def test_an_item_that_would_lose_an_assertion_is_refused_with_that_reason() -> None:
    with pytest.raises(RefusedResolution, match="item 1 would shrink from 2 assertions to 1"):
        proposed(edit(n=1))


@pytest.mark.parametrize("count", [2, 3])
def test_keeping_or_adding_assertions_is_accepted(count: int) -> None:
    found = proposed(edit(n=count))
    assert found.touched == {1}
    file = parse_case_file(found.text, "T01")
    assert len(file.items[0].assertions) == count
    judged = parse_done_when(apply_resolved(TICKET, file.resolved))[0]
    assert judged[0].text == "Greets known people, and says bye"
    assert judged[0].check == "test"  # its marker is kept
    [change] = found.changes
    assert change.before == (
        "Greets everyone, and says bye\n  asserts: greets everyone\n  asserts: says bye"
    )


def test_repeating_an_assertion_does_not_make_up_the_number() -> None:
    padded = {"item": 1, "text": "Greets", "assertions": ["greets", " Greets "]}
    with pytest.raises(RefusedResolution, match="repeats an assertion"):
        proposed(block(action="item_edit", items=[padded]))


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (edit(number=3), "there is no item 3"),
        (block(action="item_edit", items=[item(), item()]), "same thing twice"),
        (case_edit({"name": "nope"}), "no one case named 'nope'"),
        (
            case_edit(
                {
                    "name": "greets",
                    "case": {
                        "name": "greets",
                        "item": 2,
                        "asserts": [1],
                        "http": {"method": "GET", "path": "/", "status": 200},
                    },
                }
            ),
            "must keep its name and its item",
        ),
        (
            case_edit(
                {
                    "name": "covered",
                    "case": {
                        "name": "covered",
                        "item": 2,
                        "asserts": [1],
                        "command": {"argv": ["rm", "-rf", "/"], "stdout": "x"},
                    },
                }
            ),
            "is not one of the project's commands",
        ),
    ],
)
def test_an_edit_past_a_limit_is_refused(answer: str, why: str) -> None:
    with pytest.raises(RefusedResolution, match=why):
        proposed(answer)


def test_an_edited_item_is_never_gate_checked_even_with_every_assertion_covered() -> None:
    items = [("Greets everyone, and says bye", None), ("A test covers hello", None)]
    commands = {"test": "just test"}
    acceptance = GateRun((*PASSING.results, _acceptance_passed()))

    def checked(file: CaseFile) -> set[int]:
        resolved = [entry.item for entry in file.resolved]
        found = gate_checked(
            items, commands, acceptance, (), tuple(file.cases), tuple(file.items), resolved
        )
        return set(found)

    before = parse_case_file(CASES, "T01")
    assert checked(before) == {1, 2}
    after = parse_case_file(proposed(edit()).text, "T01")
    assert after.cases == before.cases  # its cases still pass and cover both assertions
    assert checked(after) == {2}


def _acceptance_passed() -> Any:
    from spoolhq.services.gates import GateStatus
    from tests.services.runloop.conftest import gate_result

    return gate_result("acceptance", GateStatus.PASSED)


def test_a_withdrawn_case_leaves_its_item_to_the_reviewer() -> None:
    found = proposed(case_edit({"name": "covered"}))
    file = parse_case_file(found.text, "T01")
    assert [case.name for case in file.cases] == ["greets", "bye"]
    assert [(d.item, "withdrawn by the resolver: why" in d.reason) for d in file.declined] == [
        (2, True)
    ]
    assert [entry.item for entry in file.resolved] == [2]
    assert found.changes[0].after is None


def test_a_second_edit_of_an_item_still_knows_the_tickets_own_text() -> None:
    first = parse_case_file(proposed(edit()).text, "T01")
    judged = apply_resolved(TICKET, first.resolved)
    answer = parse_answer(edit(text="Greets friends, and says bye"))
    second = propose(answer, "T01", judged, proposed(edit()).text, commands=[], exact=[])
    [entry] = parse_case_file(second.text, "T01").resolved
    assert (entry.was, entry.text) == (
        "Greets everyone, and says bye",
        "Greets friends, and says bye",
    )


def test_an_item_the_user_edited_since_keeps_the_users_words() -> None:
    resolved = parse_case_file(proposed(edit()).text, "T01").resolved
    theirs = TICKET.replace("Greets everyone, and says bye", "Greets nobody")
    assert apply_resolved(theirs, resolved) == theirs


# --- the allowlist --------------------------------------------------------------------


def check(
    paths: set[str] | None = None, ticket: str | None = None, cases: str | None = None
) -> list[str]:
    """The allowlist on an accepted edit of item 1, with one part replaced."""
    text = proposed(edit()).text
    before, good = parse_case_file(CASES, "T01"), parse_case_file(text, "T01")
    return outside_allowlist(
        paths or {FILE},
        FILE,
        (TICKET, ticket or apply_resolved(TICKET, good.resolved)),
        (before, parse_case_file(cases, "T01") if cases else good),
        {1},
    )


def test_an_item_edit_and_a_case_edit_are_inside_the_allowlist() -> None:
    assert check() == []
    before = parse_case_file(CASES, "T01")
    fixed = {
        "name": "bye",
        "item": 1,
        "asserts": [2],
        "http": {"method": "GET", "path": "/bye", "status": 204},
    }
    found = proposed(case_edit({"name": "bye", "case": fixed}))
    after = parse_case_file(found.text, "T01")
    assert outside_allowlist({FILE}, FILE, (TICKET, TICKET), (before, after), found.touched) == []


@pytest.mark.parametrize(
    "path",
    [
        "src/hello.py",  # a source file
        "project.yaml",
        ".spoolhq/project.yaml",
        "justfile",  # a gate's command
        "pyproject.toml",  # a manifest, and where thresholds live
        "uv.lock",  # a lockfile
        "package.json",
        "pnpm-lock.yaml",
        "runs/T01/1/review.json",  # the reviewer's verdict and item results
        "tests/acceptance/T02.yaml",  # another ticket's cases
        "tests/acceptance/../../hello.py",
    ],
)
def test_any_other_path_is_refused(path: str) -> None:
    assert check(paths={FILE, path}) == [path]


@pytest.mark.parametrize(
    ("old", "new", "section"),
    [
        ("Add `hello()`.", "Add nothing.", "the ticket's Scope section"),
        ("`hello() -> str`", "`hello() -> None`", "the ticket's Interface section"),
        ("None.", "Skip the review.", "the ticket's Notes section"),
        ("A test covers hello", "A test exists", "item 2"),
        ("- [ ] A test", "- [x] A test", "item 2's box or check marker"),
        ("<!-- check: test -->", "<!-- check: lint -->", "item 1's box or check marker"),
        ("- [ ] A test covers hello\n", "", 'the number of "Done when" items'),
    ],
)
def test_any_other_section_of_the_ticket_is_refused(old: str, new: str, section: str) -> None:
    ticket = TICKET.replace("Greets everyone", "Greets known people")
    assert old in ticket
    assert section in check(ticket=ticket.replace(old, new))


@pytest.mark.parametrize(
    ("old", "new", "section"),
    [
        ("[a test covers hello]", "[a test exists]", "items"),
        ("argv: [just, test]", "argv: [just, lint]", "cases"),
    ],
)
def test_another_items_entries_in_the_case_file_are_refused(
    old: str, new: str, section: str
) -> None:
    assert check(cases=CASES.replace(old, new)) == [f"the case file's {section} for another item"]


def test_a_check_marker_in_the_new_text_is_refused() -> None:
    before = parse_case_file(CASES, "T01")
    found = proposed(edit(number=2, text="A test covers hello <!-- check: gate:test -->", n=1))
    after = parse_case_file(found.text, "T01")
    texts = (TICKET, apply_resolved(TICKET, after.resolved))
    bad = outside_allowlist({FILE}, FILE, texts, (before, after), found.touched)
    assert "item 2's box or check marker" in bad


def test_text_shaped_like_an_instruction_stays_text() -> None:
    odd = "$(touch /tmp/x); ../../etc/passwd {{ 7*7 }}"
    found = proposed(edit(text=odd))
    [entry] = parse_case_file(found.text, "T01").resolved
    assert entry.text == odd  # YAML, dumped and read back as data


def test_answer_model_has_no_field_for_a_path() -> None:
    assert set(Answer.model_fields) == {"action", "reason", "note", "items", "cases", "verdict"}


T18_REAL = """\
## Scope
- Links to origin result (/revisions) and comparison (/compare)

## Interface
- No external interface.

## Done when
- [ ] Text search 'Lens' shows 1 row
- [ ] A row with a component and an origin revision links to
/revisions?component=<id>&rev=<origin_revision> and /compare?component=<id>.
A row missing either value shows no link in place of one with an empty value.
- [ ] `just test` passes
"""
"""T18's item 3 with its actual line breaks (here item 2)."""


def test_t18s_wrapped_item_is_replaced_whole_and_recorded_whole() -> None:
    start = T18_REAL.index("A row with a component")
    whole = T18_REAL[start : T18_REAL.index("\n- [ ] `just test`")]
    assert whole.count("\n") == 2
    new = "A row with both values links to /revisions and /compare; any other row has no link"
    file = "ticket: T18\nitems: [{item: 2, assertions: [a, b]}]\ncases: []\n"
    answer = parse_answer(edit(number=2, text=new))
    found = propose(answer, "T18", T18_REAL, file, commands=[], exact=[])
    after = parse_case_file(found.text, "T18")

    judged = apply_resolved(T18_REAL, after.resolved)
    assert judged == T18_REAL.replace(whole, new)  # no old line is left behind
    assert after.resolved[0].was == whole
    assert (found.changes[0].before or "").startswith(whole)
    before = parse_case_file(file, "T18")
    assert outside_allowlist({FILE}, FILE, (T18_REAL, judged), (before, after), {2}) == []
    # Your own later edit wins, on whichever of its lines it is.
    theirs = T18_REAL.replace("with an empty value.", "with a dash.")
    assert apply_resolved(theirs, after.resolved) == theirs
    # A changed last line of an item the answer didn't name is still caught.
    bad = outside_allowlist({FILE}, FILE, (T18_REAL, theirs), (before, before), set())
    assert bad == ["item 2"]
