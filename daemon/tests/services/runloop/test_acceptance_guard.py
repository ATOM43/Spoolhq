"""The acceptance guard: any change the branch makes under ``gates.acceptance_dir`` sends
the attempt back, including each way of loosening a case while keeping the file."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from spoolhq.services.notes import ROOT
from spoolhq.services.runloop.guards import attempt_message, edited_cases, protected_edit
from spoolhq.services.runloop.model import RunContext
from spoolhq.services.uispec import UiSpec, parse_ui_spec, split_spec
from tests.conftest import UI_SPEC, commit_file, run_git

pytestmark = pytest.mark.usefixtures("git_identity")

CASES = "tests/acceptance/T01.yaml"
ORIGINAL = """\
ticket: T01
cases:
- name: compare
  item: 1
  http:
    method: GET
    path: /api/compare?a=rev1&b=rev2
    status: 200
    json: {a: {revision: rev1}, b: {revision: rev2}}
- name: cli
  item: 2
  command: {argv: [just, cli, list], exit_code: 0, stdout: "rev1  2.5 kg"}
"""


def ctx(repo: Path, base: str) -> RunContext:
    worktree = SimpleNamespace(path=repo, base_sha=base)
    gates = SimpleNamespace(acceptance_dir="tests/acceptance")
    project = SimpleNamespace(default_branch="main", gates=gates)
    run_log = SimpleNamespace(events_since=lambda *_a, **_k: [])  # the resolver never acted
    return cast(
        RunContext,
        SimpleNamespace(
            worktree=worktree,
            ticket_id="T01",
            project=project,
            run_log=run_log,
            run=SimpleNamespace(id=1),
            notes_home=ROOT,
        ),
    )


def branch(repo: Path) -> str:
    """``main`` with T01's cases, as SpoolHQ commits them, then the ticket's branch."""
    (repo / "tests" / "acceptance").mkdir(parents=True)
    base = commit_file(repo, CASES, ORIGINAL, "spool: T01 acceptance cases")
    run_git(repo, "checkout", "--quiet", "-b", "feat")
    return base


def attempt(repo: Path, text: str) -> None:
    commit_file(repo, CASES, text, attempt_message("T01", 1))


def refused(repo: Path, base: str) -> str | None:
    assert edited_cases(ctx(repo, base)) == [CASES]
    return protected_edit(ctx(repo, base))


MESSAGE = (
    f"The agent changed its acceptance cases: {CASES}; make them pass without editing anything"
    " under tests/acceptance"
)


def test_deleting_the_case_file_is_refused(git_repo: Path) -> None:
    base = branch(git_repo)
    run_git(git_repo, "rm", "--quiet", CASES)
    run_git(git_repo, "commit", "--quiet", "--no-verify", "-m", attempt_message("T01", 1))
    assert refused(git_repo, base) == MESSAGE


def test_emptying_the_case_file_is_refused(git_repo: Path) -> None:
    base = branch(git_repo)
    attempt(git_repo, "")
    assert refused(git_repo, base) == MESSAGE


def test_changing_an_expected_status_from_200_to_400_is_refused(git_repo: Path) -> None:
    base = branch(git_repo)
    attempt(git_repo, ORIGINAL.replace("status: 200", "status: 400"))
    assert refused(git_repo, base) == MESSAGE


def test_dropping_a_field_from_an_expected_subset_is_refused(git_repo: Path) -> None:
    base = branch(git_repo)
    attempt(git_repo, ORIGINAL.replace(", b: {revision: rev2}", ""))
    assert refused(git_repo, base) == MESSAGE


def test_widening_a_stdout_match_to_always_pass_is_refused(git_repo: Path) -> None:
    base = branch(git_repo)
    attempt(git_repo, ORIGINAL.replace('stdout: "rev1  2.5 kg"', 'stdout: " "'))
    assert refused(git_repo, base) == MESSAGE


def test_adding_a_case_file_is_refused_too(git_repo: Path) -> None:
    base = branch(git_repo)
    commit_file(git_repo, "tests/acceptance/T09.yaml", "ticket: T09\n", attempt_message("T01", 1))
    assert edited_cases(ctx(git_repo, base)) == ["tests/acceptance/T09.yaml"]


SPEC = split_spec(parse_ui_spec(UI_SPEC).spec or UiSpec(), {})
HOME = "docs/ui/screens/home.md"


def ui_branch(repo: Path, spec: dict[str, str] = SPEC) -> str:
    """``main`` with the approved UI spec, then the ticket's branch."""
    (repo / "docs" / "ui" / "screens").mkdir(parents=True)
    for path, text in spec.items():
        base = commit_file(repo, path, text, "docs: UI spec for the approved plan")
    run_git(repo, "checkout", "--quiet", "-b", "feat")
    return base


@pytest.mark.parametrize("change", ["edit", "add", "delete"])
def test_changing_the_approved_ui_spec_is_refused(git_repo: Path, change: str) -> None:
    base, path = ui_branch(git_repo), HOME
    if change == "delete":
        run_git(git_repo, "rm", "--quiet", path)
        run_git(git_repo, "commit", "--quiet", "--no-verify", "-m", attempt_message("T01", 1))
    else:
        path = path if change == "edit" else "docs/ui/screens/more.md"
        commit_file(git_repo, path, "mine\n", attempt_message("T01", 1))
    assert protected_edit(ctx(git_repo, base)) == (
        f"The agent changed the approved UI spec: {path}; put them back and build what the spec"
        " says"
    )


def test_a_ui_spec_that_isnt_spoolhqs_may_be_changed(git_repo: Path) -> None:
    base = ui_branch(git_repo, {"docs/ui/spec.md": "# Our UI\n", HOME: SPEC[HOME]})
    commit_file(git_repo, HOME, "mine\n", attempt_message("T01", 1))
    commit_file(git_repo, "docs/ui/spec.md", "mine\n", attempt_message("T01", 1))
    assert protected_edit(ctx(git_repo, base)) is None


def test_reference_images_may_be_changed(git_repo: Path) -> None:
    base = ui_branch(git_repo)
    (git_repo / "docs/ui/references").mkdir()
    commit_file(git_repo, "docs/ui/references/a.png", "x", attempt_message("T01", 1))
    assert protected_edit(ctx(git_repo, base)) is None


def test_a_branch_from_before_the_approval_isnt_blamed_for_the_spec(git_repo: Path) -> None:
    base = run_git(git_repo, "rev-parse", "main").strip()
    run_git(git_repo, "branch", "early")
    ui_branch(git_repo)
    run_git(git_repo, "checkout", "--quiet", "early")
    commit_file(git_repo, "hello.py", "x = 1\n", attempt_message("T01", 1))
    assert protected_edit(ctx(git_repo, base)) is None
    run_git(git_repo, "merge", "--quiet", "--no-edit", "-m", "spool: merge main", "feat")
    run_git(git_repo, "branch", "--force", "main", "feat")
    assert protected_edit(ctx(git_repo, base)) is None


def test_main_changing_the_cases_meanwhile_does_not_count(git_repo: Path) -> None:
    base = branch(git_repo)
    commit_file(git_repo, "hello.py", "x = 1\n", attempt_message("T01", 1))
    run_git(git_repo, "checkout", "--quiet", "main")
    commit_file(git_repo, CASES, ORIGINAL + "# edited by the user\n", "user edit")
    run_git(git_repo, "checkout", "--quiet", "feat")
    run_git(git_repo, "merge", "--quiet", "--no-edit", "-m", "spool: merge main into feat", "main")
    assert edited_cases(ctx(git_repo, base)) == []
    assert protected_edit(ctx(git_repo, base)) is None
