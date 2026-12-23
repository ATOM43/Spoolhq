"""A "Done when" item that wraps reaches everyone whole: the reviewer, the case-writing
step, the gates and ``spool tickets show``. Before, each saw only its first line."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import GateResult, GateRun, GateStatus, gate_checked
from spoolhq.services.planner.acceptance import render_acceptance_prompt
from spoolhq.services.planner.criteria import is_test_item
from spoolhq.services.tickets import parse_ticket
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_notes_files import run
from tests.services.runloop.test_resolver import T18
from tests.services.runloop.test_resolver_answer import T18_REAL

WRAPPED = T18.split("## Scope")[0] + T18_REAL
WHOLE = (
    "2. A row with a component and an origin revision links to\n"
    "/revisions?component=<id>&rev=<origin_revision> and /compare?component=<id>.\n"
    "A row missing either value shows no link in place of one with an empty value.\n"
)


@pytest.mark.integration
@pytest.mark.usefixtures("git_identity")
def test_the_reviewer_and_the_case_writing_step_get_the_wrapped_item_whole(
    make_loop: LoopFactory, transcripts: Transcripts, project: Path
) -> None:
    for path in (project / "tickets").glob("*.md"):
        path.unlink()
    ticket = project / "tickets" / "T18-demands.md"
    ticket.write_text(WRAPPED, encoding="utf-8")
    reviewer = FakeRunner([transcripts.review("approve")])
    loop, _ = make_loop([transcripts.implement()], reviewer)
    run(loop)
    items = reviewer.calls[0][0].split("\n<done_when>\n")[1].split("</done_when>")[0]
    items = f"\n{items}"
    assert WHOLE in items
    assert "\n1. Text search 'Lens' shows 1 row\n" in items
    assert "\n3. `just test` passes (checked by the gates" in items

    prompt = render_acceptance_prompt(
        parse_ticket(WRAPPED, "T18-demands.md"),
        None,
        [],
        commands=[],
        has_start=True,
        max_chars=10_000,
        evidence_chars=0,
    )
    assert WHOLE in prompt

    shown = CliRunner().invoke(app, ["tickets", "show", "demo", "T18"])
    assert f"  [ ] {WHOLE[3:]}" in shown.stdout


def test_a_command_beside_a_claim_on_the_next_line_no_longer_decides_the_item() -> None:
    result = GateResult("test", "just test", GateStatus.PASSED, 0, 1.0, "", (), 0, False, None)
    items = [
        ("`just test` passes\nand the README lists it", None),
        ("`just\n  test`\n  passes", None),
    ]
    checked = gate_checked(items, {"test": "just test"}, GateRun((result,)))
    assert (checked[1].partial, checked[2].partial) == (True, False)
    assert [is_test_item(text) for text, _ in items] == [False, True]
