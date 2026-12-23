"""The authoring pass's follow-ups to T83: no literal id the ticket doesn't fix, step
references read quoted or not, the ticket's declared commands allowed as cases, the
sample data's identifiers in the prompt, and CRLF ticket files read like LF ones."""

import threading
from pathlib import Path

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import Case, CaseError, Declined, command_refusal
from spoolhq.services.planner import author_cases, check_answer
from spoolhq.services.planner.criteria import (
    EXACT_NEEDED,
    interface_commands,
    list_routes,
    ticket_undeclared,
)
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
- `GET /api/revisions → 200 [{id, revision}]`
- `GET /api/revisions/{id} → 200 {id, revision}`
- `uv run --directory backend python -m app.cli import-inputs → prints counts`
- `uv run --directory backend python -m app.cli import-inputs [--input-dir PATH] → counts`
- `uv` → too short to declare
- No external interface beyond these.

## Done when
- [ ] Comparing revision id 7 with another returns both, and /api/pages/50 has rev1's page
- [ ] Importing `Inputs/` reports 9 imported files
- [ ] `just test` passes
"""
ITEMS = "items: [{item: 1, assertions: [a]}, {item: 2, assertions: [b]}]\n"
ITEM_1 = "items: [{item: 1, assertions: [a]}]\n"
IMPORT = "uv run --directory backend python -m app.cli import-inputs"


def ticket(text: str = TICKET) -> Ticket:
    return parse_ticket(text, "T05-compare.md")


def check(body: str, commands: list[str] | None = None) -> None:
    check_answer(
        f"<cases>\n{body}</cases>", ticket(), commands=commands or ["just test"], has_start=True
    )


def http(spec: str) -> str:
    return f"{ITEM_1}cases:\n  - name: c\n    item: 1\n    asserts: [1]\n    http: {spec}\n"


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
        # The ticket fixes 7 after `id` and 50 in a path; rev1 is a name, not a number.
        "{method: GET, path: '/api/revisions/compare?from=7&to=rev1&limit=50', status: 200}",
        "{method: GET, path: /api/revisions/7, status: 200, json: {id: 7}}",
        "{method: GET, path: /api/x, status: 200, json: {count: 9, name: '12'}}",
        # An id taken from an earlier step, unquoted inside a flow mapping (T04's answer).
        "{before: [{method: GET, path: /api/projects/rev1}], method: GET,"
        " path: /api/projects/{{step1.id}}/revisions, status: 200, json: {id: {{step1.id}}}}",
    ],
)
def test_ids_the_ticket_fixes_or_an_earlier_step_gives_are_accepted(spec: str) -> None:
    check(http(spec))


def test_the_tickets_declared_commands_are_read_from_its_interface() -> None:
    declared = interface_commands(ticket())
    assert declared.exact == [IMPORT.split()]
    assert [command for command, _why in declared.unusable] == [f"{IMPORT} [--input-dir PATH]"]
    assert EXACT_NEEDED in declared.unusable[0][1]


def test_a_crlf_ticket_reads_like_an_lf_one() -> None:
    crlf = ticket(TICKET.replace("\n", "\r\n"))
    assert interface_commands(crlf) == interface_commands(ticket())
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
    case = (
        "  - name: import\n    item: 2\n    asserts: [1]\n"
        f"    command: {{argv: {IMPORT.split()}, stdout: '9'}}\n"
    )
    runner = FakeRunner(
        plan_transcript(tmp_path / "a.jsonl", f"<cases>\n{ITEMS}cases:\n{case}</cases>")
    )
    found = author_cases(settings, ticket(), runner, spec=None, home=home, cancel=threading.Event())
    assert found.error is None
    assert [c.command.argv[-1] for c in found.cases if c.command] == ["import-inputs"]
    prompt = runner.calls[0][0]
    assert "Identifiers in the sample data (its folder and file names)\n- Bracket, rev1" in prompt
    assert f"`{IMPORT}`" in prompt  # offered as a command

    longer = case.replace("import-inputs']", "import-inputs', extra]")
    cases, declined, _ = check_answer(  # nothing appended to a declaration: declined, not run
        f"<cases>\n{ITEMS}cases:\n{longer}</cases>",
        ticket(),
        commands=["just test"],
        has_start=True,
    )
    assert cases == () and EXACT_NEEDED in declined[1].reason


def declaring(*lines: str, done_when: str = "Importing reports 9 imported files") -> Ticket:
    """A ticket whose ``## Interface`` declares ``lines``, each in backticks."""
    interface = "\n".join(f"- `{line}`" for line in lines)
    head = TICKET.split("## Interface")[0]
    return ticket(f"{head}## Interface\n{interface}\n\n## Done when\n- [ ] {done_when}\n")


def run_case(declared: Ticket, argv: list[str]) -> tuple[tuple[Case, ...], tuple[Declined, ...]]:
    case = (
        f"{ITEM_1}cases:\n  - name: c\n    item: 1\n    asserts: [1]\n"
        f"    command: {{argv: {argv}, stdout: x}}\n"
    )
    return check_answer(f"<cases>\n{case}</cases>", declared, commands=[], has_start=True)[:2]


EXACT = "uv run app import-inputs --dry-run"
TARGET = "/tmp/x"  # noqa: S108 - only ever refused, never run


def test_uv_run_script_is_refused_and_does_not_allow_uv_run_rm() -> None:
    """The exploit: ``uv run <script>`` once allowed the prefix ``uv run``, so any program."""
    declared = declaring("uv run <script> → imports the configured inputs")
    assert interface_commands(declared).exact == []
    cases, declined = run_case(declared, ["uv", "run", "rm", "-rf", TARGET])
    assert cases == ()
    assert EXACT_NEEDED in declined[0].reason
    assert command_refusal(["uv", "run", "rm", "-rf", TARGET], [], []) is not None


@pytest.mark.parametrize(
    ("line", "argv"),
    [
        ("python -m <mod>", ["python", "-m", "http.server"]),
        ("npx <pkg>", ["npx", "cowsay"]),
        ("pnpm exec <x>", ["pnpm", "exec", "rm", "-rf", TARGET]),
    ],
)
def test_other_launchers_with_a_placeholder_are_refused(line: str, argv: list[str]) -> None:
    declared = declaring(line)
    assert interface_commands(declared).exact == []
    cases, declined = run_case(declared, argv)
    assert cases == () and EXACT_NEEDED in declined[0].reason


def test_a_fully_specified_declaration_allows_exactly_that_argv() -> None:
    cases, declined = run_case(declaring(f"{EXACT} → prints counts"), EXACT.split())
    assert [case.command.argv for case in cases if case.command] == [EXACT.split()]
    assert declined == ()


@pytest.mark.parametrize(
    "argv",
    [
        [*EXACT.split(), "--force"],  # one argument appended
        EXACT.split()[:-1],  # one argument removed
        ["uv", "run", "app", "--dry-run", "import-inputs"],  # same tokens, another order
    ],
    ids=["appended", "removed", "reordered"],
)
def test_anything_but_the_declared_tokens_is_refused(argv: list[str]) -> None:
    with pytest.raises(CaseError, match="not one of the project's commands"):
        run_case(declaring(EXACT), argv)


def test_an_unbalanced_quote_skips_the_declaration_and_says_why() -> None:
    declared = interface_commands(declaring('uv run app import "Inputs → counts'))
    assert declared.exact == []
    assert len(declared.unusable) == 1
    assert "can't be split into words" in declared.unusable[0][1]
    assert "quotation" in declared.unusable[0][1]


LISTS = (
    "GET /api/projects → 200 [{id, name}]",
    "GET /api/projects/{id} → 200 {id, name}",
)


def step_case(path: str) -> str:
    return http(
        f"{{before: [{{method: GET, path: {path}}}], method: GET,"
        " path: '/api/projects/{{step1.id}}', status: 200, json: {name: rev1}}"
    )


def test_an_id_read_from_a_list_route_is_refused_and_points_at_select() -> None:
    """T93: the item is no longer declined for it; the answer is retried with the fix."""
    declared = declaring(*LISTS, done_when="Project rev1 is served by name")
    assert list_routes(declared) == [("GET", "/api/projects")]
    answer = f"<cases>\n{step_case('/api/projects')}</cases>"
    with pytest.raises(
        CaseError, match=r"\{\{step1.id\}\} reads the id of GET /api/projects.*`select`"
    ):
        check_answer(answer, declared, commands=[], has_start=True)


SELECTS = (
    "{before: [{method: GET, path: /api/projects, select: {where: {name: rev1}, field: id,"
    " as: rev1_id}}], method: GET, path: '/api/projects/{{rev1_id}}', status: 200,"
    " json: {name: rev1}}"
)


def test_a_select_on_a_list_route_gets_a_case_and_other_declines_are_unchanged() -> None:
    declared = declaring(
        *LISTS,
        "uv run app seed <file> → seeds",
        done_when="Project rev1 is served by name\n- [ ] Seeds",
    )
    seed = (
        "  - name: s\n    item: 2\n    asserts: [1]\n"
        "    command: {argv: [uv, run, app, seed, x], stdout: x}\n"
    )
    answer = f"<cases>\n{http(SELECTS).replace(ITEM_1, ITEMS)}{seed}</cases>"
    cases, declined, _ = check_answer(answer, declared, commands=[], has_start=True)
    assert [case.item for case in cases] == [1]
    assert [(d.item, d.reason) for d in declined] == [
        (2, f"`uv run app seed <file>` has a placeholder; {EXACT_NEEDED}")
    ]


def test_a_select_where_with_an_unfixed_literal_id_is_refused() -> None:
    declared = declaring(*LISTS, done_when="Project rev1 is served by name")
    answer = f"<cases>\n{http(SELECTS.replace('{name: rev1}', '{id: 4}'))}</cases>"
    with pytest.raises(CaseError, match="the id 4 in its select is not fixed"):
        check_answer(answer, declared, commands=[], has_start=True)


def test_an_id_read_from_an_object_route_is_accepted() -> None:
    declared = declaring(*LISTS, done_when="Project rev1 is served by name")
    answer = f"<cases>\n{step_case('/api/projects/rev1')}</cases>"
    cases, declined, _ = check_answer(answer, declared, commands=[], has_start=True)
    assert len(cases) == 1 and declined == ()


def json_list(size: int) -> str:
    samples = ", ".join(f"{{hz: {n}}}" for n in range(size))
    return http(f"{{method: GET, path: /api/samples, status: 200, json: {{samples: [{samples}]}}}}")


def test_a_json_list_longer_than_three_needs_the_ticket_to_state_its_length() -> None:
    fifteen = declaring("GET /api/samples → 200 {samples}", done_when="It returns 15 samples")
    with pytest.raises(CaseError, match="list of 6 items and the ticket doesn't state 6"):
        check_answer(f"<cases>\n{json_list(6)}</cases>", fifteen, commands=[], has_start=True)
    check_answer(f"<cases>\n{json_list(3)}</cases>", fifteen, commands=[], has_start=True)
    six = declaring("GET /api/samples → 200 {samples}", done_when="It returns 6 samples")
    check_answer(f"<cases>\n{json_list(6)}</cases>", six, commands=[], has_start=True)


def test_a_literal_id_counts_only_in_a_path_or_after_id() -> None:
    case = f"<cases>\n{http('{method: GET, path: /api/revisions/15, status: 200}')}</cases>"
    value = declaring("GET /api/revisions/{id} → 200 {id}", done_when="rev1 has threshold_mm 15")
    with pytest.raises(CaseError, match="the id 15 in its path is not fixed"):
        check_answer(case, value, commands=[], has_start=True)
    named = declaring("GET /api/revisions/{id} → 200 {id}", done_when="revision id 15 is rev1")
    check_answer(case, named, commands=[], has_start=True)
