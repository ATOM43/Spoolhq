"""The setup ticket of existing code (T171): only what differs from main counts, and nothing
that the plan didn't approve gets in without a person."""

import json
from pathlib import Path

import pytest

from spoolhq.services.projects import load_project, save_project
from spoolhq.services.runloop import follow_ups
from spoolhq.services.runs import RunStatus
from tests.conftest import fake_tool_cmd, run_git, write_code
from tests.services.runloop import test_setup as new_stack
from tests.services.runloop.conftest import Transcripts
from tests.services.runloop.test_product import problem
from tests.services.runloop.test_setup import Setup, justfile, package, pyproject

pytestmark = pytest.mark.integration
new_project, setup = new_stack.new_project, new_stack.setup  # fixtures

INDEX = '[[index]]\nurl = "https://packages.example/simple"\n'
NODE = package(dependencies={"react": "^19.0.0"})
WAS = {
    "pyproject.toml": pyproject("rich", "click>=8"),
    "uv.toml": INDEX,
    "package.json": NODE,
    ".npmrc": "registry=https://packages.example\n",
    "loans.py": "def late(): return 1\n",
}
LEFT_OUT = "This ticket leaves out tests that failed before it"
GROUP = '[dependency-groups]\ndev = ["pytest==9.0.0", "ruff==0.14.0"]\n'
DONE = {"justfile": justfile(), "pyproject.toml": pyproject("rich", "click>=8", more=GROUP)}


@pytest.fixture
def code(new_project: Path, repo: Path) -> Path:
    """``demo`` as approving the setup of its code leaves it."""
    write_code(repo, WAS)
    data = {
        "ticket": "T01",
        "languages": ["python", "node"],
        "dependencies": {"python": ["pytest", "ruff"], "node": ["vite"]},
        "existing": True,
    }
    (new_project / ".spoolhq/setup.json").write_text(json.dumps(data), encoding="utf-8")
    return new_project


def asked(run_reason: str | None) -> str:
    assert "new dependencies need your approval" in (run_reason or ""), run_reason
    return run_reason or ""


@pytest.mark.usefixtures("code")
def test_what_was_there_and_what_the_plan_approved_ask_no_one(setup: Setup, repo: Path) -> None:
    node = package(dependencies={"react": "^19.0.0"}, devDependencies={"vite": "7.0.0"})
    run = setup({**DONE, "package.json": node})
    assert run.status is RunStatus.DONE, run.reason
    [attempt] = setup.attempts(run)
    lock = attempt.lock or {}
    assert (lock["status"], lock["approved_by"]) == ("locked", "plan")
    assert sorted(change["name"] for change in lock["dependencies"]) == ["pytest", "ruff", "vite"]
    assert run.policy is not None and run.policy["rules"] == []
    assert run.policy["waived"][0]["detail"] == "justfile, package.json, pyproject.toml, uv.lock"
    assert run_git(repo, "show", "main:uv.lock") == "locked"
    assert "install · skipped, the justfile has no recipe for it yet" in setup.lines(run)
    prompt = setup.implementer.calls[0][0]
    for text in (
        "## Setting up lint and tests",
        "What is there: no justfile.",
        "`just install`, `just lint`, `just test`, `just lock`, unless",
        "The packages aren't installed for you",
        "- Python (pyproject.toml): pytest, ruff",
    ):
        assert text in prompt
    assert "nothing is installed yet" not in prompt and "## Setting the project up" not in prompt


@pytest.mark.parametrize(
    ("files", "named"),
    [
        ({"pyproject.toml": pyproject("rich", "click>=8", "httpx==0.28.1")}, "httpx==0.28.1"),
        ({"pyproject.toml": pyproject("rich", "click>=8", "ruff>=0.14")}, "ruff>=0.14"),
        ({"pyproject.toml": pyproject("rich", "click>=8", "ruff @ git+https://x/y")}, "https://x"),
        ({"pyproject.toml": pyproject("rich==14.0.0", "click>=8")}, "rich==14.0.0"),
        ({"package.json": package(dependencies={"react": "19.0.0"})}, "react 19.0.0"),
        ({"uv.toml": INDEX.replace("packages", "evil")}, "package settings"),
        ({".npmrc": "registry=https://evil.example\n"}, "package settings"),
        ({"web/.npmrc": "a=1\n"}, "package settings"),
        (
            {"pyproject.toml": pyproject("rich", "click>=8", more="[tool.uv]\nno-index = true\n")},
            "package settings",
        ),
        (
            {"package.json": package(dependencies={"react": "^19.0.0"}, overrides={"a": "1.0.0"})},
            "package settings",
        ),
    ],
)
@pytest.mark.usefixtures("code")
def test_any_other_change_waits_for_a_person(
    setup: Setup, files: dict[str, str], named: str
) -> None:
    run = setup({**DONE, **files})
    assert run.status is RunStatus.AWAITING_APPROVAL
    reason = asked(run.reason)
    assert named in reason and next(iter(files)) in reason
    untouched = {"react ^", "click>=8"} - ({"react ^"} if "package.json" in files else set())
    assert not any(name in reason for name in untouched)


@pytest.mark.usefixtures("code")
def test_a_removed_package_and_removed_settings_wait_for_a_person(setup: Setup, repo: Path) -> None:
    run = setup({**DONE, "pyproject.toml": pyproject("rich", more=GROUP)})
    assert run.status is RunStatus.AWAITING_APPROVAL
    assert "click" in (run.reason or "") and "rich" not in (run.reason or "")
    assert run.policy is not None
    rules = {rule["rule"]: rule["detail"] for rule in run.policy["rules"]}
    assert rules["protected_paths"] == "pyproject.toml"
    assert "click" in rules["new_dependencies"]


def test_settings_that_are_gone_ask_before_anything_resolves(
    setup: Setup, code: Path, repo: Path
) -> None:
    gone = pyproject("rich", "click>=8", more='[tool.uv]\nexclude-newer = "2026-01-01"\n')
    write_code(repo, {"pyproject.toml": gone})
    run = setup(DONE)
    assert run.status is RunStatus.AWAITING_APPROVAL
    assert "package settings" in asked(run.reason)
    assert (setup.attempts(run)[0].lock or {})["status"] == "awaiting_approval"


@pytest.mark.parametrize("extra", [[], ["justfile"], ["package.json"]])
@pytest.mark.usefixtures("code")
def test_manifests_and_a_justfile_that_main_has(
    setup: Setup, repo: Path, projects_dir: Path, extra: list[str]
) -> None:
    write_code(repo, {"justfile": "hello:\n    echo hi\n"})
    settings = load_project("demo", projects_dir=projects_dir)
    settings.merge_policy.protected_paths_extra = extra
    save_project(settings, projects_dir=projects_dir)
    node = package(dependencies={"react": "^19.0.0"}, scripts={"test": "node --test"})
    run = setup({**DONE, "package.json": node})
    assert "What is there: the justfile `justfile`." in setup.implementer.calls[0][0]
    if not extra:
        assert run.status is RunStatus.DONE, run.reason
        return
    assert run.status is RunStatus.AWAITING_APPROVAL and run.policy is not None
    assert [(r["rule"], r["detail"]) for r in run.policy["rules"]] == [
        ("protected_paths", extra[0])
    ]


def test_requirements_that_move_into_a_new_pyproject_ask_no_one(
    setup: Setup, code: Path, repo: Path
) -> None:
    write_code(repo, {"pyproject.toml": None, "requirements.txt": "rich\nclick>=8\n"})
    run = setup(DONE)
    assert run.status is RunStatus.DONE, run.reason
    names = [c["name"] for c in (setup.attempts(run)[0].lock or {})["dependencies"]]
    assert sorted(names) == ["pytest", "ruff"]


def test_a_requirement_that_changes_on_the_way_asks(setup: Setup, code: Path, repo: Path) -> None:
    write_code(repo, {"pyproject.toml": None, "requirements.txt": "rich\nclick>=7\n"})
    reason = asked(setup(DONE).reason)
    assert "click>=8" in reason and "rich" not in reason


def test_the_users_own_commands_stay(setup: Setup, code: Path, projects_dir: Path) -> None:
    settings = load_project("demo", projects_dir=projects_dir)
    settings.commands.install = fake_tool_cmd("pass")
    save_project(settings, projects_dir=projects_dir)
    run = setup(DONE)
    assert run.status is RunStatus.DONE, run.reason
    assert "skipped" not in setup.lines(run).split("dependencies")[0]
    prompt = setup.implementer.calls[0][0]
    assert "a recipe for each of `just lint`, `just test`, `just lock`" in prompt
    assert " for install. " in prompt.replace("\n", " ") or " for install." in prompt
    assert "Write no recipe for the commands that are there." in prompt
    assert "The packages are installed" in prompt


@pytest.mark.usefixtures("code")
def test_the_reviewer_sees_product_code_as_a_fault(setup: Setup, repo: Path) -> None:
    setup(DONE)
    assert "A change to product code" in setup.reviewer.calls[0][0]
    assert LEFT_OUT in setup.reviewer.calls[0][0]


def test_the_reviewer_of_a_new_stack_hears_nothing_of_it(setup: Setup) -> None:
    setup(new_stack.FILES)
    assert LEFT_OUT not in setup.reviewer.calls[0][0]


@pytest.mark.usefixtures("code")
def test_a_test_that_is_left_out_lets_the_ticket_through_and_is_a_follow_up(
    setup: Setup, repo: Path, transcripts: Transcripts
) -> None:
    write_code(repo, {"tests/test_late.py": "def test_late(): assert False\n"})
    found = problem(
        kind="breaks",
        weight="edge",
        file="pyproject.toml",
        location="dependency-groups",
        against={"file": "tests/test_late.py", "location": "test_late"},
        problem="test_late is left out: late() counts the day of return as late.",
    )
    run = setup(DONE, review=transcripts.review("", file="justfile", product=[found]))
    assert run.status is RunStatus.DONE, run.reason
    assert len(setup.attempts(run)) == 1
    [kept] = follow_ups(setup.log)
    assert (kept.ticket_id, kept.kind, kept.against.location) == ("T01", "breaks", "test_late")
    assert kept.problem.startswith("test_late is left out")


def test_after_the_merge_its_rules_are_gone(setup: Setup, code: Path, repo: Path) -> None:
    write_code(repo, {"justfile": justfile(install=fake_tool_cmd("pass"))})
    run_git(repo, "tag", "ticket/T01")
    run = setup({"pyproject.toml": DONE["pyproject.toml"]})
    assert "pytest==9.0.0" in asked(run.reason)
    assert "## Setting up lint and tests" not in setup.implementer.calls[0][0]
