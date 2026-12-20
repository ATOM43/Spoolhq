"""New dependencies: names added to each manifest kind fire the rule; versions and
lockfiles don't; ``allow`` turns it off."""

from pathlib import Path

import pytest

from spoolhq.services.git import staged_changes
from spoolhq.services.runloop.dependencies import (
    added_dependencies,
    dependency_changes,
    is_pinned,
    manifest_names,
    manifest_specs,
)
from spoolhq.services.runloop.policy import evaluate
from tests.conftest import commit_file, run_git

pytestmark = pytest.mark.usefixtures("git_identity")

PYPROJECT = """\
[project]
name = "demo"
dependencies = ["fastapi==0.1", "SQLAlchemy[asyncio]>=2"]
[project.optional-dependencies]
docs = ["mkdocs"]
[dependency-groups]
dev = ["pytest>=8", {include-group = "lint"}]
lint = ["ruff"]
"""
CARGO = """\
[package]
name = "demo"
[dependencies]
serde = "1"
[dev-dependencies]
proptest = { version = "1" }
[workspace.dependencies]
tokio = "1"
"""
PACKAGE = '{"name": "x", "dependencies": {"react": "^18"}, "devDependencies": {"vitest": "1"}}'
REQUIREMENTS = "# pinned\nrequests==2.0  # http\n-r base.txt\n-e .\ngit+https://x/y.git\nattrs\n"


@pytest.mark.parametrize(
    ("name", "text", "names"),
    [
        ("pyproject.toml", PYPROJECT, {"fastapi", "sqlalchemy", "mkdocs", "pytest", "ruff"}),
        ("Cargo.toml", CARGO, {"serde", "proptest", "tokio"}),
        ("package.json", PACKAGE, {"react", "vitest"}),
        ("requirements-dev.txt", REQUIREMENTS, {"requests", "attrs"}),
        ("package.json", "{not json", set()),
        ("pyproject.toml", "[broken", set()),
    ],
)
def test_manifest_names(name: str, text: str, names: set[str]) -> None:
    assert manifest_names(name, text) == names


def staged(repo: Path, files: dict[str, str]) -> list[str]:
    base = run_git(repo, "rev-parse", "HEAD").strip()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8", newline="\n")
    run_git(repo, "add", "-A")
    return added_dependencies(repo, base, staged_changes(repo, base))


@pytest.mark.parametrize(
    ("name", "before", "after", "added"),
    [
        ("pyproject.toml", PYPROJECT, PYPROJECT.replace('"ruff"', '"ruff", "httpx"'), ["httpx"]),
        ("app/Cargo.toml", CARGO, CARGO + 'rand = "0.8"\n', ["rand"]),
        (
            "web/package.json",
            PACKAGE,
            PACKAGE.replace('"vitest"', '"left-pad": "1", "vitest"'),
            ["left-pad"],
        ),
        ("requirements.txt", REQUIREMENTS, REQUIREMENTS + "Flask>=3\n", ["flask"]),
    ],
)
def test_a_new_name_in_each_manifest_kind_is_found(
    git_repo: Path, name: str, before: str, after: str, added: list[str]
) -> None:
    (git_repo / name).parent.mkdir(exist_ok=True)
    commit_file(git_repo, name, before, "manifest")
    assert staged(git_repo, {name: after}) == added


def test_a_new_manifest_counts_all_its_names(git_repo: Path) -> None:
    assert staged(git_repo, {"package.json": PACKAGE}) == ["react", "vitest"]


def test_version_bumps_and_lockfile_only_changes_do_not_count(git_repo: Path) -> None:
    commit_file(git_repo, "requirements.txt", "requests==2.0\n", "manifest")
    commit_file(git_repo, "uv.lock", "a\n", "lock")
    assert staged(git_repo, {"requirements.txt": "requests==2.1\n", "uv.lock": "b\n"}) == []


def test_the_rule_names_the_dependencies_and_is_off_without_names() -> None:
    hit = evaluate(
        review_required=False,
        changes=[],
        max_diff_lines=400,
        protected=[],
        reviewer_summary=None,
        new_dependencies=["httpx", "rand"],
    )
    assert [(h.rule, h.detail) for h in hit.rules] == [("new_dependencies", "httpx, rand")]
    quiet = evaluate(
        review_required=False, changes=[], max_diff_lines=400, protected=[], reviewer_summary=None
    )
    assert not quiet.needs_human


@pytest.mark.parametrize(
    ("manifest", "spec", "pinned"),
    [
        ("frontend/package.json", "1.3.0", True),
        ("package.json", "7.0.0-rc.1", True),
        ("package.json", "^1.3.0", False),
        ("package.json", "~1.3.0", False),
        ("package.json", "latest", False),
        ("package.json", "1.x", False),
        ("package.json", "npm:left-pad@1.3.0", False),
        ("pyproject.toml", "httpx==0.28.1", True),
        ("requirements.txt", "SQLAlchemy[asyncio]==2.0.36 ; python_version >= '3.12'", True),
        ("pyproject.toml", "httpx>=0.28", False),
        ("pyproject.toml", "httpx==0.*", False),
        ("pyproject.toml", "httpx==0.28.1,<1", False),
        ("pyproject.toml", "httpx", False),
        ("Cargo.toml", "=1.0.215", True),
        ("Cargo.toml", '=1.0.215 {"features": ["derive"]}', True),
        ("Cargo.toml", "1.0.215", False),
        ("Cargo.toml", '{"git": "https://x/y"}', False),
    ],
)
def test_only_one_exact_version_is_pinned(manifest: str, spec: str, pinned: bool) -> None:
    assert is_pinned(manifest, spec) is pinned


def test_specs_keep_the_version_as_written() -> None:
    assert manifest_specs("package.json", PACKAGE) == {"react": "^18", "vitest": "1"}
    assert manifest_specs("Cargo.toml", CARGO) == {"serde": "1", "proptest": "1", "tokio": "1"}
    table = '[dependencies]\nserde = { version = "=1.0", features = ["derive"] }\n'
    assert manifest_specs("Cargo.toml", table) == {"serde": '=1.0 {"features": ["derive"]}'}


def test_changes_list_added_removed_and_changed_dependencies(git_repo: Path) -> None:
    (git_repo / "web").mkdir()
    commit_file(git_repo, "web/package.json", PACKAGE, "manifest")
    commit_file(git_repo, "requirements.txt", "requests==2.0\n", "manifest")
    base = run_git(git_repo, "rev-parse", "HEAD").strip()
    after = '{"dependencies": {"react": "18.3.1", "left-pad": "1.3.0"}}'
    commit_file(git_repo, "web/package.json", after, "deps")
    commit_file(git_repo, "README.md", "not a manifest\n", "docs")

    assert dependency_changes(git_repo, base) == [
        {"manifest": "web/package.json", "name": "left-pad", "before": None, "after": "1.3.0"},
        {"manifest": "web/package.json", "name": "react", "before": "^18", "after": "18.3.1"},
        {"manifest": "web/package.json", "name": "vitest", "before": "1", "after": None},
    ]
