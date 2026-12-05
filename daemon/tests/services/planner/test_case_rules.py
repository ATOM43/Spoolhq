"""The authoring pass's follow-ups to T83: no literal id the ticket doesn't fix, step
references read quoted or not, the ticket's declared commands allowed as cases, the
sample data's identifiers in the prompt, and CRLF ticket files read like LF ones."""

import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import CaseError
from spoolhq.services.planner import author_cases, check_answer
from spoolhq.services.planner.criteria import interface_commands, ticket_undeclared
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.tickets import Ticket, parse_ticket
from tests.conftest import plan_transcript

TICKET = """\
---
id: T05
title: Compare revisions
phase: 1
depends_on: []
status: ready
estimate_h: 2
needs_examples: ''
---

## Interface
- `GET /api/revisions/compare?from={id}&to={id} → 200 {from, to}`
- `uv run --directory backend python -m app.cli import-inputs [--input-dir PATH] → prints counts`
- `uv <anything>` → too short to declare
- No external interface beyond these.

## Done when
- [ ] Comparing revision 7 with another returns both, and rev1's page size is 50
- [ ] Importing `Inputs/` reports 9 imported files
- [ ] `just test` passes
"""
IMPORT = "uv run --directory backend python -m app.cli import-inputs"


def ticket(text: str = TICKET) -> Ticket:
    return parse_ticket(text, "T05-compare.md")


def check(body: str, commands: list[str] | None = None) -> None:
    check_answer(
        f"<cases>\n{body}</cases>", ticket(), commands=commands or ["just test"], has_start=True
    )


def http(spec: str) -> str:
    return f"cases:\n  - name: c\n    item: 1\n    http: {spec}\n"


@pytest.mark.parametrize(
    ("spec", "where"),
    [
        ("{method: GET, path: '/api/revisions/compare?from=1&to=2', status: 200}", "path"),
        ("{method: GET, path: /api/revisions/3, status: 200}", "path"),
        ("{method: POST, path: /api/demands, body: {project_id: 4}, status: 201}", "body"),
        ("{method: GET, path: /api/x, status: 200, json: {from: {id: 2}}}", "json"),
        ("{before: [{method: GET, path: /api/p/5}], method: GET, path: /x, status: 200}", "path"),
    ],
)
def test_a_literal_id_the_ticket_doesnt_fix_is_refused(spec: str, where: str) -> None:
    with pytest.raises(CaseError, match=f"in its {where} is not fixed by the ticket"):
        check(http(spec))


@pytest.mark.parametrize(
    "spec",
    [
        # 7 and 50 are in the ticket's text; rev1 is a name, not a number.
        "{method: GET, path: '/api/revisions/compare?from=7&to=rev1&limit=50', status: 200}",
        "{method: GET, path: /api/x, status: 200, json: {count: 9, name: '12'}}",
        # An id taken from an earlier step, unquoted inside a flow mapping (T04's answer).
        "{before: [{method: GET, path: /api/projects/rev1}], method: GET,"
        " path: /api/projects/{{step1.id}}/revisions, status: 200, json: {id: {{step1.id}}}}",
    ],
)
def test_ids_the_ticket_fixes_or_an_earlier_step_gives_are_accepted(spec: str) -> None:
    check(http(spec))


def test_the_tickets_declared_commands_are_read_from_its_interface() -> None:
    assert interface_commands(ticket()) == [IMPORT]


def test_a_crlf_ticket_reads_like_an_lf_one() -> None:
    crlf = ticket(TICKET.replace("\n", "\r\n"))
    assert interface_commands(crlf) == [IMPORT]
    assert not ticket_undeclared(crlf)
    assert [item.text for item in crlf.done_when] == [item.text for item in ticket().done_when]
    assert "\r" not in crlf.text and "\r\n" in crlf.body  # saved byte for byte


def test_a_declared_command_may_be_a_case_and_the_sample_ids_reach_the_prompt(
    workspace: Path, git_repo: Path, projects_dir: Path, home: Path, tmp_path: Path
) -> None:
    (git_repo / "Inputs" / "rev1").mkdir(parents=True)
    (git_repo / "Inputs" / "rev1" / "Bracket.csv").write_text("hz,mm\n5.0,2.1\n", "utf-8")
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.test = "just test"
    settings.context.sample_data_dir = "Inputs"
    save_project(settings, projects_dir=projects_dir)
    settings = load_project("demo", projects_dir=projects_dir)
    case = f"  - name: import\n    item: 2\n    command: {{argv: {IMPORT.split()}, stdout: '9'}}\n"
    runner = FakeRunner(plan_transcript(tmp_path / "a.jsonl", f"<cases>\ncases:\n{case}</cases>"))
    found = author_cases(settings, ticket(), runner, spec=None, home=home, cancel=threading.Event())
    assert found.error is None
    assert [c.command.argv[-1] for c in found.cases if c.command] == ["import-inputs"]
    prompt = runner.calls[0][0]
    assert "Identifiers in the sample data (its folder and file names)\n- Bracket, rev1" in prompt
    assert f"`{IMPORT}`" in prompt  # offered as a command

    with pytest.raises(CaseError, match="not one of the project's commands"):
        check(f"cases:\n{case}")  # without the ticket's declaration, still refused
