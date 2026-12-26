"""A dependency on another part of the same repository (T126): no version, no approval, and
nothing from outside gets in that way."""

import json
from pathlib import Path

import pytest

from spoolhq.services.git import staged_changes
from spoolhq.services.projects import load_project
from spoolhq.services.runloop.dependencies import (
    Tree,
    added_dependencies,
    dependency_changes,
    names_one_version,
)
from spoolhq.services.runloop.lock_text import unpinned_message
from spoolhq.services.runs import RunRegistry, RunStatus
from tests.conftest import fake_tool_cmd, run_git
from tests.services.runloop.conftest import LoopFactory, Transcripts
from tests.services.runloop.test_locking import commit, configure
from tests.services.runloop.test_machine import log_of, run_once

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("git_identity")]

CRATE = '[package]\nname = "{}"\nversion = "0.1.0"\n'
APP = "crates/app/Cargo.toml"
UV = '[project]\nname = "app"\ndependencies = [{}]\n[tool.uv.sources]\nshared = {}\n'
SHARED_PY = '[project]\nname = "Shared"\nversion = "1"\n'


def write(repo: Path, files: dict[str, str]) -> str:
    """Commit ``files`` on top; the commit before."""
    base = run_git(repo, "rev-parse", "HEAD").strip()
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text, encoding="utf-8", newline="\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "work")
    return base


def verdict(repo: Path, files: dict[str, str], name: str) -> str:
    """``local``, ``pinned`` or ``refused``: what locking makes of the dependency ``name``;
    the merge policy has to agree."""
    base = write(repo, files)
    [change] = [c for c in dependency_changes(repo, base) if c["name"] == name]
    run_git(repo, "reset", "-q", "--soft", base)
    added = added_dependencies(repo, base, staged_changes(repo, base))
    assert (name in added) is not ("local" in change)
    if "local" in change:
        return "local"
    return "pinned" if names_one_version(Tree(repo), change) else "refused"


def crate(dependency: str, **more: str) -> dict[str, str]:
    app = CRATE.format("app") + f"[dependencies]\nphysics = {dependency}\n"
    return {APP: app, "crates/physics/Cargo.toml": CRATE.format("physics"), **more}


@pytest.mark.parametrize(
    ("dependency", "expected"),
    [
        ('{ path = "../physics" }', "local"),
        ('{ path = "./../physics/", version = "0.1", features = ["x"] }', "local"),
        ('{ path = "../physics", git = "https://x/y" }', "refused"),
        ('{ path = "../physics", registry = "other" }', "refused"),
        ('{ path = "../physics", base = "elsewhere" }', "refused"),
        ('{ path = "../../../outside" }', "refused"),
        ('{ path = "../../outside" }', "refused"),
        ('{ path = "/crates/physics" }', "refused"),
        ('{ path = "../empty" }', "refused"),
        ('{ path = "../nowhere/../physics" }', "refused"),
        ('{ git = "https://x/y" }', "refused"),
        ('"0.1"', "refused"),
        ('"=0.1.0"', "pinned"),
        ("{ workspace = true }", "refused"),  # there is no root
    ],
)
def test_a_cargo_path_is_local_only_inside_the_repository(
    git_repo: Path, dependency: str, expected: str
) -> None:
    files = crate(dependency, **{"crates/empty/README.md": "no manifest\n"})
    assert verdict(git_repo, files, "physics") == expected


def test_a_path_through_a_symlink_or_to_an_ignored_folder_is_not_local(git_repo: Path) -> None:
    (git_repo / "crates").mkdir()
    (git_repo / "real").mkdir()
    (git_repo / "real/Cargo.toml").write_text(CRATE.format("physics"), encoding="utf-8")
    try:
        (git_repo / "crates/link").symlink_to("../real", target_is_directory=True)
    except OSError:
        pytest.skip("this system can't make symlinks")
    assert verdict(git_repo, crate('{ path = "../link" }'), "physics") == "refused"
    (git_repo / "crates/hidden").mkdir()
    (git_repo / "crates/hidden/Cargo.toml").write_text(CRATE.format("physics"), encoding="utf-8")
    ignored = crate('{ path = "../hidden" }', **{".gitignore": "hidden/\n"})
    assert verdict(git_repo, ignored, "physics") == "refused"


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ('physics = "=0.1.0"', "pinned"),
        ('physics = { path = "crates/physics" }', "local"),
        ('physics = "0.1"', "refused"),
        ('physics = { git = "https://x/y" }', "refused"),
        ('other = "=1.0.0"', "refused"),
    ],
)
def test_a_workspace_dependency_is_judged_by_the_roots_entry(
    git_repo: Path, entry: str, expected: str
) -> None:
    root = f'[workspace]\nmembers = ["crates/*"]\n[workspace.dependencies]\n{entry}\n'
    write(git_repo, {"Cargo.toml": root})
    files = crate('{ workspace = true, features = ["x"] }')
    assert verdict(git_repo, files, "physics") == expected
    files = crate('{ workspace = true, git = "https://x/y" }')
    assert verdict(git_repo, files, "physics") == "refused"


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("file:../shared", "local"),
        ("link:../shared", "local"),
        ("workspace:*", "local"),
        ("workspace:^1.0.0", "local"),
        ("workspace:other@*", "refused"),
        ("workspace:../../outside", "refused"),
        ("file:../../outside", "refused"),
        ("file:%2e%2e/%2e%2e/outside", "refused"),
        ("file:~/shared", "refused"),
        ("file:../shared.tgz", "refused"),
        ("^1.2.3", "refused"),
        ("1.2.3", "pinned"),
    ],
)
def test_npm_specs(git_repo: Path, spec: str, expected: str) -> None:
    files = {
        "web/package.json": json.dumps({"name": "web", "dependencies": {"@demo/shared": spec}}),
        "shared/package.json": '{"name": "@demo/shared", "version": "1.0.0"}',
    }
    assert verdict(git_repo, files, "@demo/shared") == expected


def test_a_workspace_package_that_isnt_there_is_refused(git_repo: Path) -> None:
    files = {"web/package.json": '{"dependencies": {"left-pad": "workspace:*"}}'}
    assert verdict(git_repo, files, "left-pad") == "refused"


@pytest.mark.parametrize(
    ("requirement", "source", "expected"),
    [
        ("shared", "{ workspace = true }", "local"),
        ("shared[x]>=1.0", '{ path = "../shared", editable = true }', "local"),
        ("shared", '{ path = "../../outside" }', "refused"),
        ("shared", '{ git = "https://x/y" }', "refused"),
        ("shared", '{ path = "../shared", marker = "sys_platform == \'linux\'" }', "refused"),
        ("shared", '[{ workspace = true, extra = "x" }]', "refused"),
        ("shared @ https://x/y.whl", "{ workspace = true }", "refused"),
        ("other>=1.0", "{ workspace = true }", "refused"),
    ],
)
def test_uv_sources(git_repo: Path, requirement: str, source: str, expected: str) -> None:
    files = {
        "app/pyproject.toml": UV.format(json.dumps(requirement), source),
        "shared/pyproject.toml": SHARED_PY,
    }
    assert verdict(git_repo, files, requirement[:6].rstrip(">")) == expected


def test_poetry_doesnt_read_uvs_sources_so_nothing_is_local(git_repo: Path) -> None:
    files = {
        "app/pyproject.toml": UV.format('"shared"', "{ workspace = true }"),
        "shared/pyproject.toml": SHARED_PY,
        "app/poetry.lock": "",
    }
    assert verdict(git_repo, files, "shared") == "refused"


def test_dropping_the_source_makes_the_same_requirement_a_new_package(git_repo: Path) -> None:
    """Otherwise a name let in as local would then come from the registry unseen."""
    local = UV.format('"shared==1.0"', "{ workspace = true }")
    write(git_repo, {"app/pyproject.toml": local, "shared/pyproject.toml": SHARED_PY})
    plain = '[project]\nname = "app"\ndependencies = ["shared==1.0"]\n'
    assert verdict(git_repo, {"app/pyproject.toml": plain}, "shared") == "pinned"


def test_declared_twice_the_one_from_outside_counts(git_repo: Path) -> None:
    files = crate('"0.1"')
    files[APP] += '[dev-dependencies]\nphysics = { path = "../physics" }\n'
    assert verdict(git_repo, files, "physics") == "refused"


def test_the_message_names_the_manifest_and_the_form_for_its_kind() -> None:
    changes = [
        {"manifest": APP, "name": "serde", "before": None, "after": "1"},
        {"manifest": "requirements.txt", "name": "x", "before": None, "after": "x>=1"},
    ]
    text = unpinned_message(changes)
    assert f"serde 1 in {APP}, x>=1 in requirements.txt" in text
    assert f'In {APP} write `name = "=1.2.3"`, or `name = {{ path = "../folder" }}`' in text
    assert "In requirements.txt write `name==1.2.3`" in text


def test_real_case_1_a_crate_of_the_repository_is_locked_without_asking(
    make_loop: LoopFactory,
    transcripts: Transcripts,
    registry: RunRegistry,
    projects_dir: Path,
    repo: Path,
    tmp_path: Path,
) -> None:
    commit(repo, "crates/horizon-physics/Cargo.toml", CRATE.format("horizon-physics"), "crate")
    ran = tmp_path / "locks.txt"
    configure(projects_dir, lock=fake_tool_cmd("append", ran.as_posix()))
    settings = load_project("demo", projects_dir=projects_dir)
    assert settings.merge_policy.new_dependencies == "approve"
    path = '[dependencies]\nhorizon-physics = { path = "../horizon-physics" }\n'
    added = {"crates/app/Cargo.toml": CRATE.format("app") + path, "hello.py": "x = 1\n"}
    loop, _ = make_loop([transcripts.implement(added)], [transcripts.review("approve")])

    run = run_once(loop)

    log = log_of(registry)
    assert log.get_run(run.id).status is RunStatus.DONE, log.get_run(run.id).reason
    assert ran.read_text(encoding="utf-8") == "ran\n"
    [attempt] = log.list_attempts(run.id)
    lock = attempt.lock or {}
    assert (lock["status"], lock["approved_by"]) == ("locked", "")
    assert lock["dependencies"][0]["local"] == "crates/horizon-physics"
