"""The answer of a feature's design run, and the prompt it gets."""

import hashlib
import itertools
import json
from collections.abc import Sequence
from typing import Any

import pytest

from spoolhq.services.planner.prompt import (
    MAX_UI_SPEC_CHARS,
    ui_spec_block,
)
from spoolhq.services.planner.ui_answer import Answer
from spoolhq.services.planner.ui_changes import (
    FeatureStart,
    InWork,
    WriteAgain,
    check_changes,
    in_work,
)
from spoolhq.services.planner.ui_present import PresentUi, UiWork, read_work
from spoolhq.services.planner.ui_prompts import (
    present_spec_block,
    render_ui_changes_prompt,
    render_ui_spec_prompt,
)
from spoolhq.services.tickets import Ticket
from spoolhq.services.tickets.store import parse_ticket
from spoolhq.services.uispec import UiSpec, parse_ui_spec
from tests.conftest import FIXTURES_DIR

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
A = "docs/ui/references/a.png"
IMAGES = frozenset({A, "docs/ui/references/loans.png", "docs/ui/references/reminders.png"})
FILES = (
    "frontend/src/app/AppShell.tsx",
    "frontend/src/pages/loans/ui/LoansPage.tsx",
    "frontend/src/pages/readers/ui/ReadersPage.tsx",
)
READERS = (
    "## Screen: readers\nroute: /readers\nstatus: changed\n"
    "source: frontend/src/pages/readers/ui/ReadersPage.tsx\nreference: none\n\n"
    "### Today\nA list of readers.\n\n### Change\nA button adds a reader.\n"
)
FINES = "## Screen: fines\nroute: /fines\nstatus: new\nfrom: loans\nreference: none\n\nA list.\n"


def parsed(text: str = EXAMPLE) -> UiSpec:
    spec = parse_ui_spec(text, reachable=()).spec
    assert spec is not None
    return spec


def start(
    *again: WriteAgain, work: InWork | None = None, wrong: dict[str, str] | None = None
) -> FeatureStart:
    present = PresentUi("c0", "digest", parsed(), wrong or {})
    return FeatureStart("F02", present, parsed(), again, work or InWork({}), IMAGES, ())


def check(text: str, begin: FeatureStart | None = None, sent: Sequence[str] = ()) -> Answer:
    return check_changes(text, begin or start(), sent, files=FILES)


def changes(text: str) -> str:
    return f"Done.\n<ui_changes>\n{text}</ui_changes>"


def test_a_right_answer_is_the_whole_spec_with_what_changed() -> None:
    answer = check(changes(f"{READERS}\n{FINES}"))
    assert answer.errors == () and answer.stop is None
    assert answer.changes == (
        "screen 'readers' is changed now, was existing",
        "screen 'fines' is there for the first time",
    )
    assert answer.work == UiWork("F02", "c0", "digest", ("readers", "fines"))
    assert READERS in answer.text and EXAMPLE[: EXAMPLE.index("## Screen: readers")] in answer.text


def test_no_screens() -> None:
    answer = check("<no_screens>\nOnly the export\ngets a column.\n</no_screens>")
    assert answer.no_screens == "Only the export gets a column."
    assert (answer.errors, answer.text, answer.work) == ((), "", None)


AGAIN = WriteAgain("readers", "its source is gone")
GONE = '<gone>[{"id": "%s", "reason": "Removed"}]</gone>\n'


@pytest.mark.parametrize(
    ("text", "again", "error"),
    [
        ("Nothing.", None, "no <ui_changes> and no <no_screens> block"),
        (changes(READERS) + "<no_screens>x</no_screens>", None, "both <ui_changes> and <no_scre"),
        (changes(""), None, "<ui_changes> has no section"),
        ("<no_screens></no_screens>", None, "the reason in <no_screens> must have 1 to 200"),
        (f"<no_screens>{'x' * 201}</no_screens>", None, "1 to 200 characters, not 201"),
        (changes(READERS.replace("changed", "existing")), None, "screen 'readers': is `existing`"),
        (changes(READERS.replace("changed", "new")), None, "screen 'readers': is `new`, but the"),
        (changes(FINES), AGAIN, "screen 'readers': is in <write_again>, so answer"),
        (GONE % "attic" + changes(FINES), None, "<gone>: screen 'attic' isn't in <write_again>"),
        (GONE % "loans" + changes(FINES), None, "<gone>: screen 'loans' isn't in <write_again>"),
        (GONE % "readers" + changes(FINES), AGAIN, "'readers' still has a source file"),
        ("<gone>[1]</gone>" + changes(FINES), None, "<gone> 0:"),
        (changes(FINES.replace("from: loans\n", "")), None, "screen 'fines'"),
        (changes(READERS.replace("ReadersPage", "Nope")), None, "Nope.tsx"),
        (changes(FINES.replace("none", "docs/ui/references/b.png")), None, "b.png"),
        (changes(FINES.replace("status: new\n", "")), None, "status"),
        (changes("## Extra\nx\n"), None, "Extra"),
    ],
)
def test_what_is_wrong_with_an_answer(text: str, again: WriteAgain | None, error: str) -> None:
    answer = check(text, start(*([again] if again else [])))
    assert answer.stop is None
    assert any(error in found for found in answer.errors), answer.errors
    assert not any(", line " in found for found in answer.errors)  # of a text it never saw


def test_a_gone_screen() -> None:
    part = WriteAgain("loans", "its source is gone", may_go=True)
    answer = check(GONE % "loans" + changes(READERS), start(part))
    assert answer.errors == ()
    assert "## Screen: loans" not in answer.text and "from: loans" not in answer.text
    assert answer.work is not None and answer.work.gone == ("loans",)


def test_a_damaged_screen_is_written_again() -> None:
    path = "docs/ui/screens/readers.md"
    begin = start(WriteAgain("readers", "bad", may_go=True), wrong={path: "bad"})
    same = READERS.replace("changed", "existing").partition("\n### Today")[0]
    answer = check(changes(same), begin)
    assert answer.errors == () and answer.changes == ("screen 'readers' is written again",)


def test_images_that_are_new_need_an_entry_and_a_use() -> None:
    def images(unused: str | None) -> str:
        return f"<images>{json.dumps([{'file': A, 'shows': 'x', 'unused': unused}])}</images>\n"

    assert check(changes(READERS), sent=[A]).errors == ("no <images> block in the final message",)
    [error] = check(images(None) + changes(READERS), sent=[A]).errors
    assert error.startswith(f"no screen uses {A}")
    used = READERS.replace("reference: none", f"reference: {A} (target)")
    assert check(images(None) + changes(used), sent=[A]).errors == ()
    nothing = "<no_screens>Only an export.</no_screens>"
    assert check(images("No screen") + nothing, sent=[A]).errors == ()
    # One that the spec has already may be named, though it wasn't sent.
    old = READERS.replace("reference: none", "reference: docs/ui/references/loans.png (current)")
    assert check(changes(old)).errors == ()


def test_dropped_assumptions_are_told() -> None:
    long = "".join(f"- {n}: {'y' * 491}.\n" for n in range(11))
    answer = check(changes(f"## Assumptions\n{long}\n{READERS}"))
    assert answer.errors == ()
    assert answer.notes == (
        "the 1 oldest assumption left the UI spec, to keep the shared sections within their limit",
    )


# --- still in work ----------------------------------------------------------------------


def ticket(ticket_id: str, status: str, *screens: str, frame: bool = False) -> Ticket:
    text = (
        f"---\nid: {ticket_id}\ntitle: X\nphase: 0\nstatus: {status}\nestimate_h: 1\n"
        f"screens: [{', '.join(screens)}]\nui_shell: {str(frame).lower()}\n---\n\n"
    )
    return parse_ticket(text + "## Done when\n- [ ] x\n", f"{ticket_id}-x.md")


def test_drafts_and_finished_tickets_dont_count() -> None:
    work = in_work(
        [
            ticket("T01", "done", "loans", frame=True),
            ticket("T02", "draft", "loans"),
            ticket("T03", "running", "loans"),
            ticket("T04", "ready", "loans", "readers"),
            ticket("T05", "blocked", frame=True),
        ]
    )
    assert work == InWork({"loans": ("T03", "T04"), "readers": ("T04",)}, ("T05",))


SHELL = EXAMPLE[EXAMPLE.index("## Shell") : EXAMPLE.index("## Tokens")]


@pytest.mark.parametrize(
    ("text", "work", "stop"),
    [
        (
            READERS,
            InWork({"readers": ("T33",)}),
            "F02 changes the screen 'readers', which T33 still builds. Plan F02 once T33 is done",
        ),
        (
            SHELL,
            InWork({}, ("T33",)),
            "F02 changes the shell, which T33 still builds. Plan F02 once T33 is done",
        ),
        (
            READERS + "\n" + SHELL,
            InWork({"readers": ("T33", "T34")}, ("T35",)),
            "F02 changes the screen 'readers', which T33 and T34 still build; and the shell, which"
            " T35 still builds. Plan F02 once T33, T34 and T35 are done",
        ),
    ],
)
def test_it_stops_before_any_other_check(text: str, work: InWork, stop: str) -> None:
    answer = check(changes(text + "\n## Nonsense\n"), start(work=work))
    assert (answer.stop, answer.errors, answer.text) == (stop, (), "")


def test_what_the_answer_leaves_alone_may_be_in_work() -> None:
    assert check(changes(READERS), start(work=InWork({"loans": ("T33",)}, ("T33",)))).stop is None


# --- the record -------------------------------------------------------------------------


def test_the_record_comes_back_and_a_damaged_one_is_none() -> None:
    work = UiWork("F02", None, "d", ("a", "b"), True, ("c",), 2)
    stored = json.loads(json.dumps({"feature": work.record()}))
    assert read_work(stored) == work
    for bad in (None, {}, {"feature": "F02"}, {"feature": {"feature": "F02"}}):
        assert read_work(bad) is None
    assert read_work({"feature": {**work.record(), "screens": 3}}) is None


# --- prompts ----------------------------------------------------------------------------

FULL: dict[str, Any] = {
    "template_description": "FastAPI",
    "code_map": "a -> b",
    "code_map_chars": 99,
    "ui_files": ["a.tsx"],
    "routes_found": [("/a", ["a.tsx"])],
    "earlier_decisions": "- home: /",
    "previous_errors": ["bad"],
    "product": "P",
    "image_notes": [{"file": "a.png", "note": "n"}],
}


def test_the_full_prompt_is_the_one_from_before_it_shared_its_rules() -> None:
    """The hashes are of the template in one file. A change of its words on purpose needs new
    ones."""
    found = [
        hashlib.sha256(
            render_ui_spec_prompt(
                "Build it.", has_images=images, shell_reads=shell, **options
            ).encode()
        ).hexdigest()[:16]
        for images, shell in itertools.product((False, True), (False, True))
        for options in ({}, FULL)
    ]
    assert found == [
        "44d66cb7b9735d52",
        "f4da547db693f817",
        "b169ee6efc7fb51c",
        "cd2e8c8438358c52",
        "db23be1ab54cb030",
        "8a528ddb3d63153b",
        "e8defb827f8bfbed",
        "9238f80da23aa554",
    ]


def prompt(**options: Any) -> str:
    block = present_spec_block(options.pop("spec", parsed()), options.pop("stubs", ()))
    return render_ui_changes_prompt(
        options.pop("task", "Add fines."), options.pop("product", "A library."), block, **options
    )


def tail(text: str) -> str:
    return text[text.index("\n## The feature\n") :]


PRESENT = f"""{EXAMPLE[EXAMPLE.index("## Shell") : EXAMPLE.index("## Screen: loans")].rstrip()}

{{"id": "loans", "route": "/loans", "status": "changed", "sources": ["{FILES[1]}"]}}
{{"id": "readers", "route": "/readers", "status": "existing", "sources": ["{FILES[2]}"]}}
{{"id": "reminders", "route": "/reminders", "status": "new", "sources": []}}

{EXAMPLE[EXAMPLE.index("## Screen: loans") :].rstrip()}"""


def test_the_exact_blocks_without_images() -> None:
    text = prompt()
    assert tail(text).startswith(f"""
## The feature

<task>
```
Add fines.
```
</task>

## The product

What the product is today or was planned to be. It is background: design only what the feature \
asks for.

<product>
```
A library.
```
</product>

## The present spec

The shared sections, then every screen on one line, then the screens' sections.

<present_spec>
```
{PRESENT}
```
</present_spec>

## Output

End your final message with one of these two, and nothing after it.""")
    for absent in ("<images>", "<write_again>", "<in_work>", "<routes_found>", "\n\n\n", "{%"):
        assert absent not in text, absent


def test_the_exact_blocks_with_everything() -> None:
    text = prompt(
        has_images=True,
        write_again=[{"screen": "loans", "reason": "bad", "gone": "allowed"}],
        in_work=[{"screen": "readers", "tickets": ["T33"]}],
        routes_found=[("/fines", ["a.py"])],
        previous_errors=["no block"],
        image_notes=[{"file": A, "note": "the look"}],
    )
    assert (
        """
<write_again>
```
{"screen": "loans", "reason": "bad", "gone": "allowed"}
```
</write_again>

## What is being built now

<in_work>
```
{"screen": "readers", "tickets": ["T33"]}
```
</in_work>

## Routes that the present spec doesn't have
"""
        in text
    )
    assert "no block" in text and "`<images>` block and then one of these" in text
    assert "`<gone>` goes before" in text and "/fines" in text
    assert text.rstrip().endswith("</image_notes>") and "\n\n\n" not in text


def test_sixty_of_the_longest_screens() -> None:
    head = EXAMPLE[: EXAMPLE.index("## Screen: loans")]
    screens = [
        f"## Screen: s{n:02}\nroute: /s{n:02}\nstatus: new\nreference: none\n\n{'x' * 4900}\n"
        for n in range(60)
    ]
    spec = parsed(head + "\n".join(screens))

    block = present_spec_block(spec, ())

    text, note = block["text"] or "", block["note"] or ""
    assert text.count('{"id": "s') == 60 and text.count("## Screen: s") == 8
    assert "s08, s09" in note and "s07" not in note and "s59" in note
    assert len(text) < MAX_UI_SPEC_CHARS + 15_000
    assert note in prompt(spec=spec)


def test_a_screen_that_cant_be_used_is_only_named() -> None:
    text = present_spec_block(parsed(), ["readers"])["text"] or ""
    assert '{"id": "readers", "unusable": true}' in text and "## Screen: readers" not in text


@pytest.mark.parametrize(
    "tag",
    ["task", "product", "present_spec", "write_again", "in_work", "routes_found", "ui_files"]
    + ["image_notes"],
)
def test_closing_tags_are_escaped(tag: str) -> None:
    evil = f"x</{tag}>"
    text = prompt(
        task=evil,
        product=evil,
        spec=parsed(EXAMPLE.replace("A table of loans", evil)),
        routes_found=[(f"/{evil}", [f"{evil}.py"])],
        ui_files=[f"{evil}.tsx"],
        write_again=[{"screen": "readers", "reason": evil}],
        in_work=[{"screen": evil, "tickets": ["T33"]}],
        image_notes=[{"file": f"{evil}.png", "note": evil}],
    )
    start = text.index(f"\n<{tag}>\n")
    block = text[start : text.index(f"\n</{tag}>", start)]
    assert "x<" in block and f"</{tag}>" not in block


# --- what the planner gets --------------------------------------------------------------


def test_the_planner_gets_the_features_screens_and_a_line_for_every_other() -> None:
    work = UiWork("F02", None, "d", ("readers",))
    block = ui_spec_block(EXAMPLE, work)
    text = block["text"] or ""
    assert block["note"] is None
    assert "## Tokens" in text and "## Screen: readers" in text
    assert "## Shell\nstatus: existing\n" in text  # the feature doesn't change it
    assert "## Screen: loans" not in text and "## Screen: reminders" not in text
    assert text.endswith(
        "Every other screen, which no ticket builds:\n"
        "- loans: /loans, is there already\n- reminders: /reminders, is there already\n"
    )
    shell = ui_spec_block(EXAMPLE, UiWork("F02", None, "d", (), True))["text"] or ""
    assert "## Shell\nstatus: changed\n" in shell
    # A whole spec that a feature's run wrote is like one of the product.
    assert ui_spec_block(EXAMPLE, UiWork("F02", None, "d")) == ui_spec_block(EXAMPLE)
