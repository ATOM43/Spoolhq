import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app, plan
from spoolhq.services.agents import ClaudeCliRunner, FakeRunner
from spoolhq.services.projects import RoleSettings, load_project, save_project
from tests.conftest import (
    DASHBOARD_PLAN,
    FIXTURES_DIR,
    PNG,
    REFERENCES,
    FakeBackend,
    dashboard_plan,
    dashboard_without_commands,
    design_answer,
    new_stack_plan,
    new_stack_transcript,
    plan_transcript,
    setup_transcript,
    stack_transcript,
    with_screens,
)

runner = CliRunner()

TICKET = """\
---
id: {id}
title: Ticket {id}
phase: 0
depends_on: [{deps}]
status: {status}
estimate_h: 1
---

## Done when
- [ ] It works
"""


def write(tickets: Path, ticket_id: str, deps: str = "", status: str = "ready") -> Path:
    path = tickets / f"{ticket_id}-x.md"
    path.write_text(TICKET.format(id=ticket_id, deps=deps, status=status), encoding="utf-8")
    return path


def make_project(projects_dir: Path, name: str = "demo") -> Path:
    tickets = projects_dir / name / "tickets"
    tickets.mkdir(parents=True)
    return tickets


def copy_dashboard(projects_dir: Path) -> Path:
    shutil.copytree(FIXTURES_DIR / "dashboard", projects_dir / "dashboard")
    return projects_dir / "dashboard" / "tickets"


def set_status(*args: str) -> tuple[int, str]:
    result = runner.invoke(app, ["tickets", "set-status", *args])
    return result.exit_code, result.output


# plan check ---------------------------------------------------------------------------


def test_check_valid_plan(projects_dir: Path) -> None:
    copy_dashboard(projects_dir)
    result = runner.invoke(app, ["plan", "check", "dashboard"])
    assert result.exit_code == 0, result.output
    assert result.output == "plan is valid (18 tickets)\n"


def test_check_reports_problems_and_invalid_files(projects_dir: Path) -> None:
    tickets = make_project(projects_dir)
    write(tickets, "T01", "T02")
    write(tickets, "T02", "T01")
    write(tickets, "T03", "T99")
    (tickets / "T04-broken.md").write_text("no frontmatter\n", encoding="utf-8")
    result = runner.invoke(app, ["plan", "check", "demo"])
    assert result.exit_code == 1
    assert result.output.splitlines() == [
        "Plan problems (2):",
        "  T03 depends on T99, which does not exist",
        "  cycle: T01 → T02 → T01",
        "",
        "Invalid ticket files (1):",
        "  tickets/T04-broken.md: line 1: the file must start with a '---' line opening the "
        "frontmatter",
    ]


def test_check_invalid_files_only(projects_dir: Path) -> None:
    tickets = make_project(projects_dir)
    write(tickets, "T01")
    (tickets / "notes.md").write_text("---\nid: T02\n---\n", encoding="utf-8")
    result = runner.invoke(app, ["plan", "check", "demo"])
    assert result.exit_code == 1
    assert result.output.splitlines()[0] == "Invalid ticket files (1):"


def test_check_one_ticket_and_unknown_project(projects_dir: Path) -> None:
    write(make_project(projects_dir), "T01")
    assert runner.invoke(app, ["plan", "check", "demo"]).output == "plan is valid (1 ticket)\n"
    result = runner.invoke(app, ["plan", "check", "nope"])
    assert result.exit_code == 1
    assert "error: no project 'nope'" in result.output


# plan next ----------------------------------------------------------------------------


def test_next_on_the_dashboard(projects_dir: Path) -> None:
    copy_dashboard(projects_dir)
    result = runner.invoke(app, ["plan", "next", "dashboard"])
    assert result.exit_code == 0, result.output
    assert result.output == "T01 · Repository and tooling\n"

    assert set_status("dashboard", "T01", "running")[0] == 0
    result = runner.invoke(app, ["plan", "next", "dashboard"])
    assert result.exit_code == 0
    assert result.output == "nothing to run: T01 is running\n"

    assert set_status("dashboard", "T01", "done")[0] == 0
    assert runner.invoke(app, ["plan", "next", "dashboard"]).output == "T02 · Backend scaffold\n"


def test_next_refuses_an_invalid_plan(projects_dir: Path) -> None:
    tickets = make_project(projects_dir)
    write(tickets, "T01", "T02")
    write(tickets, "T02", "T01")
    result = runner.invoke(app, ["plan", "next", "demo"])
    assert result.exit_code == 1
    assert result.output == "error: the plan has problems:\n  cycle: T01 → T02 → T01\n"


def test_next_refuses_invalid_files(projects_dir: Path) -> None:
    tickets = make_project(projects_dir)
    write(tickets, "T01")
    (tickets / "T02-broken.md").write_text("no frontmatter\n", encoding="utf-8")
    result = runner.invoke(app, ["plan", "next", "demo"])
    assert result.exit_code == 1
    lines = result.output.splitlines()
    assert lines[0] == "Invalid ticket files (1):"
    assert lines[-1] == "Fix them first (spool plan check)."


# plan summary -------------------------------------------------------------------------


def test_summary_of_the_dashboard(projects_dir: Path) -> None:
    copy_dashboard(projects_dir)
    result = runner.invoke(app, ["plan", "summary", "dashboard"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "draft:             0",
        "ready:             18",
        "running:           0",
        "awaiting_approval: 0",
        "blocked:           0",
        "done:              0",
        "",
        "remaining:     38.5h",
        "critical path: T01 → T02 → T04 → T07 → T08 → T11 → T12 → T15 → T16 → T17 → T18 (23h)",
    ]


def test_summary_when_all_done_and_invalid(projects_dir: Path) -> None:
    tickets = make_project(projects_dir)
    write(tickets, "T01", status="done")
    result = runner.invoke(app, ["plan", "summary", "demo"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-2:] == ["remaining:     0h", "critical path: none"]

    write(tickets, "T02", "T03")
    result = runner.invoke(app, ["plan", "summary", "demo"])
    assert result.exit_code == 1
    assert "T02 depends on T03, which does not exist" in result.output


# tickets set-status -------------------------------------------------------------------


def test_set_status_changes_only_the_status_line(projects_dir: Path) -> None:
    tickets = copy_dashboard(projects_dir)
    path = tickets / "T01-repository-and-tooling.md"
    before = path.read_text(encoding="utf-8")
    assert set_status("dashboard", "T01", "running") == (0, "T01: ready → running\n")
    assert path.read_text(encoding="utf-8") == before.replace(
        "status: ready\n", "status: running\n"
    )
    assert set_status("dashboard", "T01", "running") == (0, "T01 is already running\n")


def test_set_status_refusals(projects_dir: Path) -> None:
    tickets = copy_dashboard(projects_dir)
    before = {path.name: path.read_bytes() for path in tickets.iterdir()}
    assert set_status("dashboard", "T02", "running") == (
        1,
        "error: T02 cannot start: waits for T01\n",
    )
    code, output = set_status("dashboard", "T01", "done")
    assert code == 1
    assert output == (
        "error: T01: ready → done is not allowed; from ready a ticket can move to draft or "
        "running\n"
    )
    code, output = set_status("dashboard", "T01", "doing")
    assert code == 1
    assert output.startswith("error: unknown status 'doing'")
    code, output = set_status("dashboard", "T42", "ready")
    assert (code, output) == (1, "error: no ticket T42 in project 'dashboard'\n")
    assert {path.name: path.read_bytes() for path in tickets.iterdir()} == before


def test_set_status_blocked_cannot_jump_to_done(projects_dir: Path) -> None:
    write(make_project(projects_dir), "T01", status="blocked")
    code, output = set_status("demo", "T01", "done")
    assert code == 1
    assert "T01: blocked → done is not allowed" in output


def test_set_status_on_an_invalid_file(projects_dir: Path) -> None:
    tickets = make_project(projects_dir)
    (tickets / "T01-x.md").write_text(
        TICKET.format(id="T01", deps="", status="ready").replace("phase: 0", "phase: x"),
        encoding="utf-8",
    )
    code, output = set_status("demo", "T01", "draft")
    assert code == 1
    assert output.startswith("tickets/T01-x.md: phase:")


# plan generate / show / approve ---------------------------------------------------------


def use_planner(monkeypatch: pytest.MonkeyPatch, *transcripts: Path) -> FakeRunner:
    planner = FakeRunner(list(transcripts), render=with_screens)
    monkeypatch.setattr(plan, "make_runner", lambda project: planner)
    return planner


def test_generate_prints_the_summary(plan_project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_planner(monkeypatch, DASHBOARD_PLAN)
    result = runner.invoke(app, ["plan", "generate", "demo"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == "wrote 18 draft tickets (39.5h)"
    assert lines[1].startswith("critical path: T01 → T02 → T04 → T07 → T08")
    assert lines[2] == "What the planner understood:"
    assert "problems:\n  none\n" in result.stdout
    assert lines[-1] == "review the drafts (spool plan show demo), then: spool plan approve demo"


def test_generate_needs_the_planner_and_only_the_planner(
    plan_project: Path, projects_dir: Path, fake_backend: FakeBackend
) -> None:
    down = ClaudeCliRunner(which=lambda name: None, model="m")
    fake_backend("fake-down", down)
    fake_backend("fake-up", FakeRunner([DASHBOARD_PLAN]))
    settings = load_project("demo", projects_dir=projects_dir)
    settings.agents.planner = RoleSettings(backend="fake-down")
    save_project(settings, projects_dir=projects_dir)
    result = runner.invoke(app, ["plan", "generate", "demo"])
    assert result.exit_code == 1
    assert "error: the planner can't run: Claude Code is not installed" in result.output
    assert not list((plan_project / "tickets").glob("*.md"))

    settings.agents.planner = RoleSettings(backend="fake-up")
    settings.agents.reviewer = RoleSettings(backend="fake-down")
    save_project(settings, projects_dir=projects_dir)
    result = runner.invoke(app, ["plan", "generate", "demo"])
    assert result.exit_code == 0, result.output


def test_generate_passes_the_template_description(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    planner = use_planner(monkeypatch, DASHBOARD_PLAN)
    description = tmp_path / "template.md"
    description.write_text("FastAPI and React, CI included.", encoding="utf-8")

    result = runner.invoke(
        app, ["plan", "generate", "demo", "--template-description", str(description)]
    )

    assert result.exit_code == 0, result.output
    assert "FastAPI and React, CI included." in planner.calls[0][0]


def test_generate_reports_kept_and_deleted_tickets(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_planner(monkeypatch, DASHBOARD_PLAN)
    assert runner.invoke(app, ["plan", "generate", "demo"]).exit_code == 0
    edited = plan_project / "tickets" / "T05-assessment-logic.md"
    edited.write_text(edited.read_text(encoding="utf-8") + "\nnote\n", encoding="utf-8")
    data = dashboard_plan()
    data["tickets"] = [t for t in data["tickets"] if t["id"] not in ("T05", "T18")]
    use_planner(monkeypatch, plan_transcript(tmp_path / "again.jsonl", data))

    result = runner.invoke(app, ["plan", "generate", "demo"])

    assert result.exit_code == 0, result.output
    assert "kept: T05\ndeleted: T18\n" in result.stdout


def test_generate_fails_on_invalid_output(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bad = plan_transcript(tmp_path / "bad.jsonl", "nothing")
    use_planner(monkeypatch, bad, bad)

    result = runner.invoke(app, ["plan", "generate", "demo"])

    assert result.exit_code == 1
    assert "error: planner output invalid: no <plan> block in the final message" in result.stderr
    assert list((plan_project / "tickets").iterdir()) == []


def test_generate_runs_the_design_run_first(
    ui_project: Path,
    git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (git_repo / "docs" / "ui" / "references").mkdir(parents=True)
    (git_repo / "docs" / "ui" / "references" / "a.gif").write_bytes(b"GIF89a")
    design = plan_transcript(tmp_path / "design.jsonl", design_answer())
    planner = use_planner(monkeypatch, design, DASHBOARD_PLAN)

    result = runner.invoke(app, ["plan", "generate", "demo"])

    assert result.exit_code == 0, result.output
    assert len(planner.calls) == 2 and "A table of parts." in planner.calls[1][0]
    assert result.stdout.splitlines()[:4] == [
        "UI spec: 1 screen (1 new), 1 without an image, 1 assumption, 1 skipped file",
        f"  {ui_project / 'UI.md'}",
        "note: skipped in docs/ui/references, not a PNG or JPEG: docs/ui/references/a.gif",
        "wrote 18 draft tickets (39.5h)",
    ]


def test_generate_stops_when_the_design_run_fails(
    ui_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    bad = plan_transcript(tmp_path / "bad.jsonl", "nothing")
    planner = use_planner(monkeypatch, bad, bad, DASHBOARD_PLAN)
    result = runner.invoke(app, ["plan", "generate", "demo"])
    assert result.exit_code == 1 and len(planner.calls) == 2
    assert "error: design run's UI spec is invalid: no <ui_spec> block" in result.stderr


def test_generate_fails_without_a_spec(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (workspace / "CONTEXT.md").unlink()
    use_planner(monkeypatch, DASHBOARD_PLAN)
    result = runner.invoke(app, ["plan", "generate", "demo"])
    assert result.exit_code == 1
    assert "error: no CONTEXT.md in" in result.stderr


def test_show_lists_the_drafts_and_the_problems(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "no draft tickets" in runner.invoke(app, ["plan", "show", "demo"]).stdout
    use_planner(monkeypatch, DASHBOARD_PLAN)
    runner.invoke(app, ["plan", "generate", "demo"])

    result = runner.invoke(app, ["plan", "show", "demo"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == ["ID", "ESTIMATE", "DEPENDS", "ON", "TITLE"]
    assert lines[7].split()[:5] == ["T07", "3h", "T04,", "T05,", "T06"]
    assert "18 drafts, 39.5h" in lines
    assert lines[-3:-1] == ["problems:", "  none"]
    assert lines[-1].startswith("note: 18 tickets, 2.2 h on average. Fewer, larger tickets")

    write(plan_project / "tickets", "T19", "T99", status="draft")
    shown = runner.invoke(app, ["plan", "show", "demo"]).stdout
    assert "  T19 depends on T99, which does not exist" in shown
    # T19 is written in the old format: its items are read as diff, said once.
    [note, _size] = [line for line in shown.splitlines() if line.startswith("note: ")]
    assert note.startswith("note: T19: some 'Done when' items say nothing about how")


def test_show_names_what_the_plan_leaves_out(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (plan_project / "CONTEXT.md").write_text("- Publish it\n- Fax it\n", encoding="utf-8")
    coverage = [
        {"part": "S1", "items": [], "why": "person", "note": "Needs an account"},
        {"part": "S2", "items": [], "why": "out_of_scope", "note": "Not now"},
    ]
    plan = {"tickets": dashboard_plan()["tickets"][:1], "coverage": coverage}
    use_planner(monkeypatch, plan_transcript(tmp_path / "plan.jsonl", plan))
    runner.invoke(app, ["plan", "generate", "demo"])

    lines = runner.invoke(app, ["plan", "show", "demo"]).stdout.splitlines()
    assert lines[-3:] == [
        "Not built by this plan:",
        "  S1 (only a person can do it): Publish it: Needs an account",
        "  S2 (out of scope): Fax it: Not now",
    ]


def test_generate_and_show_say_what_the_planner_understood(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (plan_project / "CONTEXT.md").write_text("- List loans\n- Fax it\n", encoding="utf-8")
    understood = [
        {"text": "All loans are listed.", "kind": "stated", "parts": ["S1"]},
        {"text": "The newest loan is first.", "kind": "assumed", "parts": ["S1", "S2"]},
        {"text": "A fax has one page.", "kind": "assumed", "parts": ["S2"]},
    ]
    plan = {"tickets": dashboard_plan()["tickets"][:1], "understood": understood}
    spec = "- List loans\n- Fax it\n"
    use_planner(monkeypatch, plan_transcript(tmp_path / "plan.jsonl", plan, spec=spec))
    block = """What the planner understood:
  Assumed:
    The newest loan is first. (S1: List loans; S2: Fax it)
    A fax has one page. (S2: Fax it)
  Stated in the task:
    All loans are listed. (S1: List loans)
  Something wrong? Correct the task and run: spool plan generate demo
problems:
"""
    assert block in runner.invoke(app, ["plan", "generate", "demo"]).stdout
    assert block in runner.invoke(app, ["plan", "show", "demo"]).stdout
    runner.invoke(app, ["plan", "approve", "demo"])
    assert "understood" not in runner.invoke(app, ["plan", "show", "demo"]).stdout


def test_approve_moves_the_drafts_then_has_nothing_to_approve(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_planner(monkeypatch, DASHBOARD_PLAN)
    runner.invoke(app, ["plan", "generate", "demo"])

    result = runner.invoke(app, ["plan", "approve", "demo"])
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("approved 18 tickets: T01, T02, T03")

    again = runner.invoke(app, ["plan", "approve", "demo"])
    assert (again.exit_code, again.stderr) == (1, "error: nothing to approve\n")


def test_approve_refuses_a_cycle(plan_project: Path) -> None:
    tickets = plan_project / "tickets"
    write(tickets, "T01", "T02", status="draft")
    write(tickets, "T02", "T01", status="draft")

    result = runner.invoke(app, ["plan", "approve", "demo"])

    assert result.exit_code == 1
    assert result.stderr == "error: cannot approve the plan: cycle: T01 → T02 → T01\n"


def test_generate_names_the_items_still_failing_after_the_re_ask(
    plan_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data = {"tickets": dashboard_plan()["tickets"][:1]}
    data["tickets"][0]["done_when"] = [{"text": "PROGRESS.md has an entry", "check": "diff"}]
    bad = plan_transcript(tmp_path / "bad.jsonl", data)
    use_planner(monkeypatch, bad, bad)

    result = runner.invoke(app, ["plan", "generate", "demo"])

    assert result.exit_code == 0, result.output
    assert "1 items still fail the check rules after a re-ask;" in result.stdout
    assert '  T01 item 1 "PROGRESS.md has an entry": names PROGRESS.md' in result.stdout


@pytest.mark.usefixtures("git_identity")
def test_an_empty_project_gets_its_stack(
    empty_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    none = stack_transcript(tmp_path / "none.jsonl", None, "It needs Go")
    use_planner(monkeypatch, none)
    failed = runner.invoke(app, ["plan", "generate", "demo"])
    assert failed.exit_code == 1
    assert "error: No built-in template fits this spec: It needs Go. SpoolHQ can" in failed.stderr

    plan = dashboard_without_commands(tmp_path / "plan.jsonl")
    use_planner(monkeypatch, stack_transcript(tmp_path / "stack.jsonl"), plan)
    result = runner.invoke(app, ["plan", "generate", "demo"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[:2] == ["stack: fixture", "  It fits"]
    assert "problems:\n  none\n" in runner.invoke(app, ["plan", "show", "demo"]).stdout

    approved = runner.invoke(app, ["plan", "approve", "demo"])
    assert approved.exit_code == 0, approved.output
    assert approved.stdout.splitlines()[:2] == [
        "put fixture into the repository",
        "set in project.yaml: install, lint, test",
    ]


@pytest.mark.usefixtures("git_identity", "fake_programs")
def test_a_new_stack_is_printed_with_the_plan_and_at_approval(
    empty_project: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plan = plan_transcript(tmp_path / "plan.jsonl", new_stack_plan())
    use_planner(monkeypatch, new_stack_transcript(tmp_path / "stack.jsonl"), plan)
    result = runner.invoke(app, ["plan", "generate", "demo"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[:2] == ["stack: new stack", "  It asks for a CLI"]
    assert (
        "new stack: A command line tool on Typer\n  It asks for a CLI\n"
        "approving also approves these dependencies for the setup ticket T01:\n"
        "  Python (pyproject.toml): typer, pytest\n"
    ) in result.stdout

    approved = runner.invoke(app, ["plan", "approve", "demo"])
    assert approved.exit_code == 0, approved.output
    assert approved.stdout.splitlines() == [
        "new stack: A command line tool on Typer",
        "  It asks for a CLI",
        "approved these dependencies for the setup ticket T01:",
        "  Python (pyproject.toml): typer, pytest",
        "set in project.yaml: install, lint, test, format, format_check, lock",
        "approved 3 tickets: T01, T02, T03",
    ]


@pytest.mark.usefixtures("git_identity", "code_project")
def test_the_setup_of_existing_code_is_printed_with_the_plan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    plan = plan_transcript(tmp_path / "plan.jsonl", new_stack_plan())
    use_planner(monkeypatch, setup_transcript(tmp_path / "setup.jsonl"), plan)
    result = runner.invoke(app, ["plan", "generate", "demo"])
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("setup: existing code\n  No linter and no runner\n")
    assert "existing code: Python with uv\n  No linter and no runner\n" in result.stdout
    approved = runner.invoke(app, ["plan", "approve", "demo"])
    assert approved.stdout.splitlines()[2:5] == [
        "approved these packages for the setup ticket T01:",
        "  Python (pyproject.toml): pytest, ruff",
        "set in project.yaml: install, lint, test, lock",
    ]


def test_a_plan_with_a_ui_shows_its_screens(
    ui_project: Path,
    git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    git_identity: None,
) -> None:
    design = plan_transcript(tmp_path / "design.jsonl", design_answer())
    use_planner(monkeypatch, design, DASHBOARD_PLAN)
    assert runner.invoke(app, ["plan", "generate", "demo"]).exit_code == 0
    lines = runner.invoke(app, ["plan", "show", "demo"]).stdout.splitlines()
    assert lines[0].split() == ["ID", "ESTIMATE", "DEPENDS", "ON", "SCREENS", "TITLE"]
    assert "app shell, home  Repository and tooling" in lines[1]
    assert lines[-3:-1] == ["problems:", "  none"]
    assert lines[-1].startswith("note: 18 tickets, 2.2 h on average. Fewer, larger tickets")

    ui, spec = ui_project / "UI.md", (ui_project / "UI.md").read_text("utf-8")
    ui.write_text(ui.read_text("utf-8").replace("Screen: home", "Screen: parts"), "utf-8")
    shown = runner.invoke(app, ["plan", "show", "demo"]).stdout
    assert "  T01 names the screen 'home', which UI.md doesn't have." in shown
    assert "note: No ticket builds: parts\n" in shown
    refused = runner.invoke(app, ["plan", "approve", "demo"])
    assert refused.exit_code == 1 and "names the screen 'home'" in refused.output

    ui.write_text(spec, "utf-8")
    image = git_repo / REFERENCES / "a.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(PNG)
    approved = runner.invoke(app, ["plan", "approve", "demo"])
    assert approved.exit_code == 0, approved.output
    lines = approved.stdout.splitlines()
    assert lines[0].startswith("committed 1 image from docs/ui/references (")
    assert lines[1].startswith("committed the UI spec to docs/ui (")
    assert lines[2].startswith("approved 18 tickets")


def test_approve_names_missing_files_and_asks(plan_project: Path) -> None:
    path = write(plan_project / "tickets", "T01", status="draft")
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("status:", "inputs: [data/a.csv]\nstatus:", 1), encoding="utf-8")
    shown = runner.invoke(app, ["plan", "show", "demo"]).stdout
    assert "files that aren't ready:\n  data/a.csv (missing) for T01\n" in shown

    refused = runner.invoke(app, ["plan", "approve", "demo"], input="n\n")
    assert refused.exit_code == 1 and "data/a.csv (missing) for T01" in refused.stderr
    assert "status: draft" in path.read_text(encoding="utf-8")
    approved = runner.invoke(app, ["plan", "approve", "demo", "--yes"])
    assert approved.exit_code == 0, approved.output
    assert "status: ready" in path.read_text(encoding="utf-8")
