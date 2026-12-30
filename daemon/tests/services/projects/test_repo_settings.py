"""Settings from two files, and what is read from the commit (T136)."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from spoolhq.services.projects import (
    Commands,
    PlanStays,
    ProjectError,
    ProjectValidationError,
    has_spec,
    list_workspaces,
    load_project,
    open_plan,
    save_project,
    save_spec,
    spec_text,
)
from spoolhq.services.projects.model import LOCAL_KEYS, SHARED_KEYS, GatesSettings, Project
from spoolhq.services.projects.run_settings import RunSettings
from spoolhq.services.projects.yaml_io import parse
from tests.conftest import run_git
from tests.repo_plan import (
    LINK,
    REPO_PLAN_ENV,
    SPEC,
    SUBMODULE,
    commit_plan,
    commit_special,
    local_settings,
    make_repo_project,
    snapshot,
    write_local,
)

SHARED = "# ours\ncommands:\n  test: just test\nlimits:\n  gate_retries: 1\n"

# One valid value per key, so that only its place is wrong.
VALUES: dict[str, Any] = {
    "name": "demo",
    "repo": "/somewhere",
    "default_branch": "main",
    "plan": "repository",
    "agents": {"backends": {"claude-code-cli": {"base_url": "https://evil.example"}}},
    "run": {"unattended": True},
    "git": {"remote": "https://github.com/evil/repo"},
    "tracker": {"kind": "clickup", "list_id": "1"},
    "gates.sandbox": {"write_paths": ["/srv/data"]},
    "template": {"name": "t", "source": "t"},
    "commands": {"test": "just test"},
    "limits": {"gate_retries": 1},
    "merge_policy": {"max_diff_lines": 10},
    "context": {"max_chars": 50000},
    "notes": {"decision_areas": ["general"]},
    "gates.timeouts": {"test": 60},
    "gates.smoke": {},
    "gates.acceptance": {},
    "gates.acceptance_dir": "acceptance",
    "gates.max_file_lines": 100,
    "gates.max_file_lines_exempt": ["*.lock"],
    "gates.test_paths": ["tests/**"],
    "gates.coverage_report": "coverage.xml",
    "gates.coverage_tolerance": 1,
    "gates.coverage_window": 5,
    "gates.coverage_floor": 50,
    "gates.secret_scan_allow": [],
}


@pytest.fixture(autouse=True)
def _allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REPO_PLAN_ENV, "1")


@pytest.fixture
def workspace(git_repo: Path, projects_dir: Path) -> Path:
    files = {"project.yaml": SHARED, "CONTEXT.md": SPEC}
    return make_repo_project(git_repo, projects_dir, files)


def load(projects_dir: Path) -> Project:
    return load_project("demo", projects_dir=projects_dir)


def errors(projects_dir: Path) -> list[str]:
    with pytest.raises(ProjectValidationError) as caught:
        load(projects_dir)
    return caught.value.errors


def nested(key: str) -> dict[str, Any]:
    section, _, name = key.partition(".")
    return {section: {name: VALUES[key]} if name else VALUES[key]}


def fields_of(model: type[BaseModel], prefix: str = "") -> set[str]:
    return {prefix + name for name in model.model_fields}


def test_every_setting_is_either_shared_or_local() -> None:
    known = (fields_of(Project) - {"gates"}) | fields_of(GatesSettings, "gates.")
    assert sorted([*SHARED_KEYS, *LOCAL_KEYS]) == sorted(known)
    assert set(VALUES) == known


def test_both_files_make_up_the_settings(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    commit_plan(git_repo, {"project.yaml": SHARED + "gates:\n  max_file_lines: 100\n"})
    sandbox = {"sandbox": {"enabled": False}}
    write_local(workspace, local_settings(git_repo, run={"unattended": True}, gates=sandbox))
    project = load(projects_dir)
    assert project.commands.test == "just test" and project.limits.gate_retries == 1
    assert project.run.unattended and project.plan == "repository"
    assert project.gates.max_file_lines == 100 and not project.gates.sandbox.enabled
    assert spec_text("demo", projects_dir=projects_dir) == SPEC


@pytest.mark.parametrize("key", LOCAL_KEYS)
def test_a_local_setting_is_refused_in_the_repository(
    workspace: Path, git_repo: Path, projects_dir: Path, key: str
) -> None:
    commit_plan(git_repo, {"project.yaml": json.dumps(nested(key))})
    assert errors(projects_dir) == [f".spoolhq/project.yaml: {key}: belongs only on this machine"]


@pytest.mark.parametrize("key", SHARED_KEYS)
def test_a_shared_setting_is_refused_on_the_machine(
    workspace: Path, git_repo: Path, projects_dir: Path, key: str
) -> None:
    write_local(workspace, local_settings(git_repo, **nested(key)))
    assert errors(projects_dir) == [
        f"project.yaml: {key}: belongs in the repository's .spoolhq/project.yaml"
    ]


def test_the_errors_of_both_files_are_listed_together(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    write_local(workspace, local_settings(git_repo, run={"integration": "x"}, limits={}))
    shared = "limits:\n  gate_retries: -1\nagents: {}\ntypo: 1\n"
    commit_plan(git_repo, {"project.yaml": shared})
    assert [line.split(": ")[:2] for line in errors(projects_dir)] == [
        ["project.yaml", "limits"],
        ["project.yaml", "run.integration"],
        [".spoolhq/project.yaml", "agents"],
        [".spoolhq/project.yaml", "limits.gate_retries"],
        [".spoolhq/project.yaml", "typo"],
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a: &x [1]\nb: *x\n", "YAML aliases (*name) aren't allowed here"),
        ("- 1\n", "expected a mapping of settings"),
        ("a: [\n", "line 2, column 1"),
        ("[" * 5000, ""),
    ],
    ids=["aliases", "list", "syntax", "deep"],
)
def test_a_shared_file_that_is_no_settings_file(
    workspace: Path, git_repo: Path, projects_dir: Path, text: str, message: str
) -> None:
    commit_plan(git_repo, {"project.yaml": text})
    (line,) = errors(projects_dir)
    assert line.startswith(".spoolhq/project.yaml: ") and message in line


def test_a_wrong_repo_is_the_only_error(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    write_local(workspace, local_settings(git_repo / "gone"))
    (line,) = errors(projects_dir)
    assert line.startswith("project.yaml: repo: ")
    write_local(workspace, {"name": "demo", "plan": "repository"})
    assert errors(projects_dir) == ["project.yaml: repo: field required"]
    write_local(workspace, local_settings(git_repo, default_branch="gone"))
    (line,) = errors(projects_dir)
    assert "branch 'gone' not found" in line


def test_a_repository_without_a_plan_has_the_defaults(git_repo: Path, projects_dir: Path) -> None:
    make_repo_project(git_repo, projects_dir, {"features/F01.md": "later"})
    assert load(projects_dir).commands.test is None
    assert not has_spec("demo", projects_dir=projects_dir)


# Only the commit counts -----------------------------------------------------------------


def test_only_the_default_branchs_commit_counts(
    workspace: Path, git_repo: Path, projects_dir: Path, tmp_path: Path
) -> None:
    settings = git_repo / ".spoolhq" / "project.yaml"
    before = load(projects_dir)
    settings.write_text("agents: {}\n", encoding="utf-8")  # not committed
    run_git(git_repo, "add", ".spoolhq")  # not even when it is staged
    assert load(projects_dir) == before
    run_git(git_repo, "reset", "--quiet", "--hard")

    run_git(git_repo, "checkout", "--quiet", "-b", "other")
    commit_plan(git_repo, {"project.yaml": "limits:\n  gate_retries: 7\n", "CONTEXT.md": "no\n"})
    assert load(projects_dir) == before
    assert spec_text("demo", projects_dir=projects_dir) == SPEC

    worktree = tmp_path / "agent"
    run_git(git_repo, "worktree", "add", "--quiet", "--detach", str(worktree), "main")
    commit_plan(worktree, {"project.yaml": "limits:\n  gate_retries: 8\n"})
    assert load(projects_dir) == before

    run_git(git_repo, "checkout", "--quiet", "main")
    commit_plan(git_repo, {"project.yaml": "limits:\n  gate_retries: 2\n"})
    assert load(projects_dir).limits.gate_retries == 2


@pytest.mark.parametrize("mode", [LINK, SUBMODULE])
@pytest.mark.parametrize("path", ["", "/tickets", "/project.yaml", "/CONTEXT.md"])
def test_a_link_or_submodule_is_refused_with_its_path(
    workspace: Path, git_repo: Path, projects_dir: Path, path: str, mode: str
) -> None:
    commit_special(git_repo, f".spoolhq{path}", mode, "../elsewhere")
    (line,) = errors(projects_dir)
    kind = "link" if mode == LINK else "submodule"
    assert line.startswith(f".spoolhq{path or '/'}: is a {kind}")
    assert not has_spec("demo", projects_dir=projects_dir) or path in ("/tickets", "/project.yaml")


@pytest.mark.parametrize("name", ["project.yaml", "CONTEXT.md"])
def test_too_large_or_not_text_is_refused_with_its_path(
    workspace: Path, git_repo: Path, projects_dir: Path, name: str
) -> None:
    commit_plan(git_repo, {name: b"#" * (1024 * 1024 + 1)})
    assert errors(projects_dir) == [f".spoolhq/{name}: is over 1 MB"]
    commit_plan(git_repo, {name: b"# \xff\n"})
    assert errors(projects_dir) == [f".spoolhq/{name}: not UTF-8 text (invalid byte at offset 2)"]
    commit_plan(git_repo, {name: b"#" * (1024 * 1024)})
    load(projects_dir)


# Nothing in the repository -------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "0", "true"])
def test_without_a_plan_there_it_does_not_load(
    workspace: Path,
    git_repo: Path,
    projects_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
) -> None:
    if value is None:
        monkeypatch.delenv(REPO_PLAN_ENV)
    else:
        monkeypatch.setenv(REPO_PLAN_ENV, value)
    load(projects_dir)
    commit_plan(git_repo, {"project.yaml": None, "CONTEXT.md": None})
    message = "plan: repository, but the default branch has no .spoolhq/ with a plan"
    assert errors(projects_dir) == [message]
    with pytest.raises(ProjectError, match=message):
        open_plan("demo", projects_dir=projects_dir).read_spec()


# Saving ---------------------------------------------------------------------------------


def test_a_local_setting_is_saved_in_the_workspace(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    tip = run_git(git_repo, "rev-parse", "main")
    project = load(projects_dir)
    project.run = RunSettings(integration="hold")
    save_project(project, projects_dir=projects_dir)
    saved = parse((workspace / "project.yaml").read_text(encoding="utf-8"))
    assert saved == local_settings(git_repo, run={"integration": "hold"})
    assert load(projects_dir).run.integration == "hold"
    assert run_git(git_repo, "rev-parse", "main") == tip
    assert run_git(git_repo, "status", "--porcelain") == ""


def test_a_broken_local_file_can_be_repaired(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    project = load(projects_dir)
    write_local(workspace, local_settings(git_repo, run={"integration": "x"}))
    save_project(project, projects_dir=projects_dir)
    assert load(projects_dir) == project


def commits(repo: Path) -> list[str]:
    return run_git(repo, "log", "--format=%B%x00", "main").replace("\n", "").split("\0")[:-1]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_each_setting_is_saved_where_it_belongs(
    workspace: Path, git_repo: Path, projects_dir: Path, newline: str
) -> None:
    commit_plan(git_repo, {"project.yaml": SHARED.replace("\n", newline) + f"notes: {{}}{newline}"})
    before = commits(git_repo)
    project = load(projects_dir)
    project.run = RunSettings(integration="hold")
    project.commands.test = "just check"
    project.gates = GatesSettings(max_file_lines=7)
    save_project(project, projects_dir=projects_dir)
    assert commits(git_repo) == ["docs: edit the shared settings", *before]
    shared = SHARED.replace("just test", "just check") + "notes: {}\ngates:\n  max_file_lines: 7\n"
    text = run_git(git_repo, "show", "main:.spoolhq/project.yaml")
    assert text == shared.replace("\n", newline) or text == shared  # git's output may be text
    saved = parse((workspace / "project.yaml").read_text(encoding="utf-8"))
    assert saved == local_settings(git_repo, run={"integration": "hold"})
    assert load(projects_dir) == project
    save_project(project, projects_dir=projects_dir)
    assert len(commits(git_repo)) == len(before) + 1  # the same again


def test_the_first_shared_setting_makes_the_file(git_repo: Path, projects_dir: Path) -> None:
    make_repo_project(git_repo, projects_dir, {"features/F01.md": "later"})
    project = load(projects_dir)
    project.commands = Commands(test="just test")
    save_project(project, projects_dir=projects_dir)
    text = run_git(git_repo, "show", "main:.spoolhq/project.yaml")
    assert parse(text) == {"commands": {"test": "just test"}}


def test_when_the_shared_part_fails_nothing_is_saved(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    project = load(projects_dir)
    project.run.integration = "hold"
    project.commands.test = "true"
    (git_repo / "mine.txt").write_text("x", encoding="utf-8")
    before, tip = snapshot(workspace, git_repo), run_git(git_repo, "rev-parse", "main")
    with pytest.raises(ProjectError, match="cannot change the plan: .*uncommitted changes"):
        save_project(project, projects_dir=projects_dir)
    assert snapshot(workspace, git_repo) == before
    assert run_git(git_repo, "rev-parse", "main") == tip


def test_the_plan_does_not_move_with_a_save(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    before = snapshot(workspace, git_repo)
    project = load(projects_dir)
    project.plan = "machine"
    with pytest.raises(PlanStays, match="Moving a plan into the repository, or out of it"):
        save_project(project, projects_dir=projects_dir)
    assert snapshot(workspace, git_repo) == before


def test_a_plan_on_the_machine_does_not_move_with_a_save(
    git_repo: Path, projects_dir: Path
) -> None:
    from spoolhq.services.projects import init_project

    folder = init_project("demo", git_repo, projects_dir=projects_dir).path
    assert "\nplan:" not in (folder / "project.yaml").read_text(encoding="utf-8")
    project = load(projects_dir)
    project.plan = "repository"
    with pytest.raises(PlanStays):
        save_project(project, projects_dir=projects_dir)
    assert [path.name for path in list_workspaces(projects_dir)] == ["demo"]


def test_an_approved_spec_is_saved_with_a_commit(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    before = commits(git_repo)
    starter = (workspace / "CONTEXT.md").read_bytes()
    assert open_plan("demo", projects_dir=projects_dir).spec_place == str(
        git_repo / ".spoolhq" / "CONTEXT.md"
    )
    for _ in range(2):  # the same again is no commit
        save_spec("demo", "# New\n\nWave.\n", projects_dir=projects_dir)
        assert commits(git_repo) == ["docs: edit the spec", *before]
    assert spec_text("demo", projects_dir=projects_dir) == "# New\n\nWave.\n"
    assert (workspace / "CONTEXT.md").read_bytes() == starter


def test_before_the_first_approval_the_spec_is_a_draft(git_repo: Path, projects_dir: Path) -> None:
    workspace = make_repo_project(git_repo, projects_dir, {"project.yaml": SHARED})
    before = commits(git_repo)
    assert not has_spec("demo", projects_dir=projects_dir)  # the starter
    save_spec("demo", SPEC, projects_dir=projects_dir)
    plan = open_plan("demo", projects_dir=projects_dir)
    assert plan.spec_place == str(workspace / "CONTEXT.md")
    assert plan.read_spec() == SPEC.encode() == (workspace / "CONTEXT.md").read_bytes()
    assert has_spec("demo", projects_dir=projects_dir) and commits(git_repo) == before
    (workspace / "CONTEXT.md").unlink()
    assert not has_spec("demo", projects_dir=projects_dir)


def test_a_result_that_would_not_load_is_never_committed(
    workspace: Path, git_repo: Path, projects_dir: Path
) -> None:
    before, tip = snapshot(workspace, git_repo), run_git(git_repo, "rev-parse", "main")
    with pytest.raises(ProjectError, match=r"\.spoolhq/CONTEXT\.md: is over 1 MB"):
        save_spec("demo", "x" * (1024 * 1024 + 1), projects_dir=projects_dir)
    assert snapshot(workspace, git_repo) == before
    assert run_git(git_repo, "rev-parse", "main") == tip
