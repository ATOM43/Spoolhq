"""A ticket's part of the approved UI spec, in the prompts of a run (T106)."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from spoolhq.cli import app
from spoolhq.services.agents import FakeRunner
from spoolhq.services.context import UiView
from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import ticket_ui
from spoolhq.services.runs import AttemptKind, RunRegistry, RunStatus
from spoolhq.services.tickets import load_ticket
from spoolhq.services.uispec import SPEC_FILE, parse_ui_spec, split_spec
from tests.conftest import FIXTURES_DIR, commit_file, run_git
from tests.services.context.conftest import block
from tests.services.runloop.conftest import LoopFactory, Transcripts, write_ticket
from tests.services.runloop.test_unattended import log_of, phases

pytestmark = pytest.mark.integration

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
REVISIONS = "docs/ui/screens/revisions.md"
DEMANDS = "docs/ui/screens/demands.md"
SHELL = "Left navigation: a new entry, Demands, after Compare."
IN_REVISIONS = "A failed result gets a Create demand button."
IN_DEMANDS = "A DataTable of demands"


def names(
    project: Path, ticket_id: str, screens: Sequence[str] = (), *, app_shell: bool = False
) -> None:
    """Give a ticket its two UI fields."""
    path = project / "tickets" / f"{ticket_id}-say-hello.md"
    fields = f"estimate_h: 1\nscreens: [{', '.join(screens)}]\nui_shell: {str(app_shell).lower()}\n"
    path.write_text(path.read_text("utf-8").replace("estimate_h: 1\n", fields), "utf-8")


@pytest.fixture
def spec(repo: Path, project: Path) -> Path:
    """The example spec committed on ``main``; T01 builds ``revisions``."""
    parsed = parse_ui_spec(EXAMPLE).spec
    assert parsed is not None
    (repo / "docs/ui/screens").mkdir(parents=True)
    for path, text in split_spec(parsed, {}).items():
        commit_file(repo, path, text, f"spec: {path}")
    names(project, "T01", ["revisions"])
    return repo


def view(projects_dir: Path, ticket_id: str = "T01") -> tuple[UiView | None, tuple[str, ...]]:
    ticket = load_ticket("demo", ticket_id, projects_dir=projects_dir)
    return ticket_ui(load_project("demo", projects_dir=projects_dir), projects_dir, ticket)


def run(loop: Any) -> None:
    loop.start("demo", "next", "T01")
    loop.wait("demo")


def clash(against: str, weight: str) -> dict[str, Any]:
    return {
        "kind": "contradicts",
        "file": "hello.py",
        "location": "hello",
        "against": {"file": against, "location": "Change"},
        "problem": "No Create demand button.",
        "fix": "Add it.",
        "weight": weight,
        "covered_by": None,
    }


def test_both_agents_get_the_same_block_and_a_clash_is_fixed(
    spec: Path, project: Path, make_loop: LoopFactory, transcripts: Transcripts, registry: Any
) -> None:
    write_ticket(project, "T02", status="done")
    names(project, "T02", ["revisions"])
    names(project, "T03", ["demands", "revisions"])
    shown = CliRunner().invoke(app, ["prompt", "show", "demo", "T01"]).stdout
    implementer = FakeRunner([transcripts.implement({"hello.py": f"x = {n}\n"}) for n in (1, 2)])
    reviewer = FakeRunner(
        [
            transcripts.review("", product=[clash(REVISIONS, "main")]),
            transcripts.review("approve", product=[]),
        ]
    )
    run(make_loop(implementer, reviewer)[0])

    log = log_of(registry)
    assert log.get_run(1).status is RunStatus.DONE
    assert [a.kind for a in log.list_attempts(1)] == [
        AttemptKind.INITIAL,
        AttemptKind.REVIEW_RETRY,
    ]
    prompts = [prompt for prompt, _ in (*implementer.calls, *reviewer.calls)]
    assert len(prompts) == 4
    [found] = {block(text, "ui_spec") for text in (shown, *prompts)}
    assert SHELL in found and IN_REVISIONS in found and IN_DEMANDS not in found
    assert found.endswith("same screens:\n\n- T03 · Say hello T03 (ready)")
    assert "It goes against the UI spec (contradicts)" in prompts[1]
    first = prompts[0]
    assert first.index("</ticket>\n") < first.index("\n<ui_spec>\n")
    assert not [p for p in phases(log) if p["phase"] == "ui_spec"]


def test_a_shell_ticket_gets_the_shared_sections_and_others_nothing(
    spec: Path, project: Path, projects_dir: Path
) -> None:
    names(project, "T02", app_shell=True)
    shell, missing = view(projects_dir, "T02")
    assert shell is not None and SHELL in shell.shared
    assert (shell.screens, shell.others, missing) == ((), (), ())
    assert shell.files == {SPEC_FILE, REVISIONS, DEMANDS, "docs/ui/screens/compare.md"}
    assert view(projects_dir, "T03") == (None, ())
    settings = load_project("demo", projects_dir=projects_dir)
    settings.context.ui_spec = False
    save_project(settings, projects_dir=projects_dir)
    assert view(projects_dir) == (None, ())


def test_a_copy_that_isnt_on_the_default_branch_changes_nothing(
    spec: Path, projects_dir: Path
) -> None:
    before = view(projects_dir)
    run_git(spec, "checkout", "--quiet", "-b", "feat/T01-x")
    commit_file(spec, REVISIONS, "No button.\n", "reworded")
    (spec / SPEC_FILE).write_text("No shell.\n", encoding="utf-8")
    assert view(projects_dir) == before


def test_without_a_screen_that_is_unknown_missing_or_broken(
    spec: Path, project: Path, projects_dir: Path
) -> None:
    names(project, "T02", ["demands", "nope"])
    found, missing = view(projects_dir, "T02")
    assert found is not None and [file for file, _ in found.screens] == [DEMANDS]
    assert missing == ("the UI spec on main has no screen 'nope'",)

    # `demands` is reached from `revisions`, whose file goes; only T01 loses something.
    run_git(spec, "rm", "--quiet", REVISIONS)
    run_git(spec, "commit", "--quiet", "-m", "gone")
    assert view(projects_dir, "T02") == (found, missing)
    lost, missing = view(projects_dir)
    assert lost is not None and SHELL in lost.shared and lost.screens == ()
    assert missing == (f"{REVISIONS} on main can't be used: it is missing",)

    text = (spec / DEMANDS).read_text("utf-8")
    commit_file(spec, DEMANDS, text.replace("status: new", "status: planned"), "broken")
    broken, missing = view(projects_dir, "T02")
    assert broken is not None and broken.screens == ()
    assert missing[0].startswith(f"{DEMANDS} on main can't be used: status must be existing")


def test_a_spec_that_isnt_spoolhqs_gives_nothing(spec: Path, projects_dir: Path) -> None:
    commit_file(spec, SPEC_FILE, "# Our own UI notes\n", "ours")
    assert view(projects_dir) == (None, ())


def test_a_run_goes_on_without_a_broken_spec_and_says_so(
    spec: Path, make_loop: LoopFactory, transcripts: Transcripts, registry: RunRegistry
) -> None:
    text = (spec / SPEC_FILE).read_text("utf-8")
    commit_file(spec, SPEC_FILE, text.replace("status: changed", "status: odd", 1), "broken")
    implementer = FakeRunner([transcripts.implement()])
    run(make_loop(implementer, [transcripts.review("approve", product=[])])[0])

    log = log_of(registry)
    assert log.get_run(1).status is RunStatus.DONE
    assert "ui_spec" not in implementer.calls[0][0]
    [line] = [p["text"] for p in phases(log) if p["phase"] == "ui_spec"]
    assert line.startswith("T01 · UI spec · the UI spec on main can't be used: Shell, line")
    shown = CliRunner().invoke(app, ["prompt", "show", "demo", "T01"])
    assert shown.exit_code == 0 and "the UI spec on main can't be used" in shown.stderr
