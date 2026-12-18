"""`spool prompt show`."""

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.context import (
    ContextInputs,
    DependencyView,
    RepoDocs,
    TicketView,
    build_implementer_prompt,
)
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.tickets import load_ticket
from tests.conftest import FIXTURES_DIR, run_git

runner = CliRunner()
CONTEXT = FIXTURES_DIR / "context"
T02 = """\
---
id: T02
title: Daemon and CLI scaffold
phase: 0
depends_on: []
status: done
estimate_h: 2
---

## Done when
- [x] It runs
"""


def add_tickets(workspace: Path) -> None:
    tickets = workspace / "tickets"
    tickets.mkdir(exist_ok=True)
    shutil.copyfile(CONTEXT / "T04.md", tickets / "T04-project-workspace-and-settings.md")
    (tickets / "T02-daemon-and-cli-scaffold.md").write_text(T02, encoding="utf-8")


def test_show_prints_the_prompt(workspace: Path, git_repo: Path, projects_dir: Path) -> None:
    add_tickets(workspace)
    shutil.copyfile(CONTEXT / "CLAUDE.md", git_repo / "CLAUDE.md")
    shutil.copyfile(CONTEXT / "CONTEXT.md", workspace / "CONTEXT.md")  # a real spec

    result = runner.invoke(app, ["prompt", "show", "demo", "T04"])

    assert result.exit_code == 0, result.stderr
    ticket = load_ticket("demo", "T04", projects_dir=projects_dir)
    expected = build_implementer_prompt(
        ContextInputs(
            ticket=TicketView(
                "T04",
                ticket.meta.title,
                ticket.body,
                (DependencyView("T02", "Daemon and CLI scaffold", "done"),),
            ),
            spec=(workspace / "CONTEXT.md").read_text(encoding="utf-8"),
            repo_docs=RepoDocs(claude_md=(CONTEXT / "CLAUDE.md").read_text(encoding="utf-8")),
            commands={"lint": "just lint", "test": "just test"},  # install runs only in the gates
        )
    )
    assert result.stdout == expected.text
    assert result.stderr == (
        f"template: default · {expected.chars:,} of 120,000 characters\n"
        "Code map: not included here (built only during runs).\n"
    )
    assert str(git_repo) not in result.stdout


def test_show_reports_cuts_and_uses_an_override(workspace: Path, git_repo: Path) -> None:
    add_tickets(workspace)
    (git_repo / "CLAUDE.md").write_text("- rule\n" * 4_000, encoding="utf-8")
    (workspace / "prompts").mkdir()
    (workspace / "prompts" / "implementer.md.j2").write_text(
        "{{ ticket.id }}\n{{ claude_md.text if claude_md else '' }}\n", encoding="utf-8"
    )

    result = runner.invoke(app, ["prompt", "show", "demo", "T04"])

    assert result.exit_code == 0, result.stderr
    assert result.stdout.startswith("T04\n- rule\n")
    lines = result.stderr.splitlines()
    assert lines[0].startswith("template: prompts/implementer.md.j2 · ")
    assert lines[1] == "CLAUDE.md: [trimmed: kept the first 15,995 of 28,000 characters]"
    assert lines[-1] == "Code map: not included here (built only during runs)."


def test_no_code_map_note_when_the_map_is_off(workspace: Path, projects_dir: Path) -> None:
    add_tickets(workspace)
    settings = load_project("demo", projects_dir=projects_dir)
    settings.context.code_map_chars = 0
    save_project(settings, projects_dir=projects_dir)

    result = runner.invoke(app, ["prompt", "show", "demo", "T04"])

    assert result.exit_code == 0, result.stderr
    assert "Code map" not in result.stderr


def test_unknown_ticket(workspace: Path) -> None:
    add_tickets(workspace)
    result = runner.invoke(app, ["prompt", "show", "demo", "T99"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "ticket T99 not found in 'demo'" in result.stderr


def test_invalid_ticket_reports_its_errors(workspace: Path) -> None:
    add_tickets(workspace)
    path = workspace / "tickets" / "T04-project-workspace-and-settings.md"
    path.write_text(path.read_text(encoding="utf-8").replace("ready", "doing"), encoding="utf-8")
    result = runner.invoke(app, ["prompt", "show", "demo", "T04"])
    assert result.exit_code == 1
    assert "status: must be one of" in result.stderr


def test_unknown_project() -> None:
    result = runner.invoke(app, ["prompt", "show", "nope", "T04"])
    assert result.exit_code == 1
    assert "no project 'nope'" in result.stderr


def test_override_error_exits_1(workspace: Path) -> None:
    add_tickets(workspace)
    (workspace / "prompts").mkdir()
    (workspace / "prompts" / "implementer.md.j2").write_text("{{ nope }}\n", encoding="utf-8")
    result = runner.invoke(app, ["prompt", "show", "demo", "T04"])
    assert result.exit_code == 1
    assert result.stderr == (
        "error: prompts/implementer.md.j2: undefined variable 'nope' (line 1)\n"
    )


def test_missing_dependency_is_shown(workspace: Path) -> None:
    add_tickets(workspace)
    (workspace / "tickets" / "T02-daemon-and-cli-scaffold.md").unlink()
    result = runner.invoke(app, ["prompt", "show", "demo", "T04"])
    assert result.exit_code == 0, result.stderr
    assert "- T02 · (not found) (missing)" in result.stdout


def test_a_starter_spec_is_left_out_and_a_real_one_renders_as_before(
    workspace: Path, git_repo: Path
) -> None:
    add_tickets(workspace)
    starter = runner.invoke(app, ["prompt", "show", "demo", "T04"]).stdout
    assert "<spec>\n" not in starter and "## The project spec" not in starter
    (workspace / "CONTEXT.md").write_text("", encoding="utf-8")
    assert runner.invoke(app, ["prompt", "show", "demo", "T04"]).stdout == starter

    shutil.copyfile(CONTEXT / "CONTEXT.md", workspace / "CONTEXT.md")
    real = runner.invoke(app, ["prompt", "show", "demo", "T04"]).stdout
    start, end = real.index("\n## The project spec\n"), real.index("</spec>\n") + len("</spec>\n")
    assert "Agent Orchestrator" in real[start:end] or len(real[start:end]) > 200
    # Nothing but the spec section differs: no placeholder stands in for it.
    assert real[:start] + real[end:] == starter


@pytest.mark.usefixtures("git_identity")
def test_show_skips_a_committed_claude_md_symlink(
    workspace: Path, git_repo: Path, tmp_path: Path
) -> None:
    add_tickets(workspace)
    secret = tmp_path / "outside" / "secret.txt"
    secret.parent.mkdir()
    secret.write_text("OUTSIDE-MARKER-7f3a\n", encoding="utf-8")
    (git_repo / "CLAUDE.md").symlink_to(secret)
    run_git(git_repo, "-c", "core.symlinks=true", "add", "CLAUDE.md")
    run_git(git_repo, "commit", "--quiet", "-m", "link")

    result = runner.invoke(app, ["prompt", "show", "demo", "T04"])

    assert result.exit_code == 0, result.stderr
    assert "OUTSIDE-MARKER-7f3a" not in result.stdout + result.stderr
    note = "[skipped: CLAUDE.md is a symlink in the repository]"
    assert f"<claude_md>\n{note}\n</claude_md>" in result.stdout
    assert f"CLAUDE.md: {note}\n" in result.stderr
