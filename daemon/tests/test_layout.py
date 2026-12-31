"""Keep ``tests/`` mirroring ``src/spoolhq/`` (see "Layout" in docs/testing.md), and the
decisions index matching ``docs/decisions/``."""

import base64
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import Distribution
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML

from tests import skips
from tests.conftest import FIXTURES_DIR, TESTS_DIR

PACKAGE_DIR = TESTS_DIR.parent / "src" / "spoolhq"


def folders() -> list[Path]:
    """Every folder under ``tests/`` except shared fixture data and caches."""
    return sorted(
        path
        for path in TESTS_DIR.rglob("*")
        if path.is_dir()
        and path != FIXTURES_DIR
        and FIXTURES_DIR not in path.parents
        and "__pycache__" not in path.parts
        and not path.name.startswith(".")
    )


def test_no_test_files_directly_in_tests() -> None:
    stray = sorted(
        path.name for path in TESTS_DIR.glob("test_*.py") if path.name != Path(__file__).name
    )
    assert stray == [], f"move these into the folder that mirrors the code they test: {stray}"


def test_every_test_folder_mirrors_a_package() -> None:
    unmatched = [
        folder.relative_to(TESTS_DIR).as_posix()
        for folder in folders()
        if not (PACKAGE_DIR / folder.relative_to(TESTS_DIR)).is_dir()
    ]
    assert unmatched == [], f"no matching package under src/spoolhq/ for: {unmatched}"


def test_every_test_folder_has_init() -> None:
    missing = [
        folder.relative_to(TESTS_DIR.parent).as_posix()
        for folder in [TESTS_DIR, *folders()]
        if not (folder / "__init__.py").is_file()
    ]
    assert missing == [], f"add an empty __init__.py to: {missing}"


# DECISIONS.md and docs/decisions/ (scripts/check_decisions.py, run by `just lint`).


def _script(name: str, folder: Path = TESTS_DIR.parents[1] / "scripts") -> Any:
    path = folder / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _check_decisions() -> Any:
    return _script("check_decisions")


def _decisions(root: Path, index: list[str], entries: list[str]) -> Path:
    (root / "docs" / "decisions").mkdir(parents=True)
    (root / "DECISIONS.md").write_text("# Decisions\n\n" + "\n".join(index) + "\n", "utf-8")
    (root / "docs" / "decisions" / "core.md").write_text("\n".join(entries) + "\n", "utf-8")
    return root


GOOD_INDEX = ["001 · One · docs/decisions/core.md", "002 · Two. · docs/decisions/core.md"]
GOOD_ENTRIES = ["1. **One** (T01). Why.", "2. **Two.** Why."]


def test_the_repo_decisions_layout_is_consistent() -> None:
    assert _check_decisions().problems(TESTS_DIR.parents[1]) == []


def test_a_consistent_fixture_passes(tmp_path: Path) -> None:
    root = _decisions(tmp_path, GOOD_INDEX, GOOD_ENTRIES)
    assert _check_decisions().problems(root) == []


def test_a_missing_number_fails(tmp_path: Path) -> None:
    index = [GOOD_INDEX[0], "003 · Three · docs/decisions/core.md"]
    entries = [GOOD_ENTRIES[0], "3. **Three** Why."]
    found = _check_decisions().problems(_decisions(tmp_path, index, entries))
    assert found == ["DECISIONS.md: 2 is missing (numbers must have no gaps)"]


def test_an_entry_missing_from_the_area_files_fails(tmp_path: Path) -> None:
    found = _check_decisions().problems(_decisions(tmp_path, GOOD_INDEX, GOOD_ENTRIES[:1]))
    assert found == ["DECISIONS.md: 2 has no entry in docs/decisions/"]


def test_a_duplicated_number_fails(tmp_path: Path) -> None:
    index = [*GOOD_INDEX, GOOD_INDEX[1]]
    entries = [*GOOD_ENTRIES, GOOD_ENTRIES[1]]
    found = _check_decisions().problems(_decisions(tmp_path, index, entries))
    assert "DECISIONS.md: 2 is listed 2 times" in found
    assert "docs/decisions: 2 has 2 entries" in found


def test_a_mismatched_title_fails(tmp_path: Path) -> None:
    index = [GOOD_INDEX[0], "002 · Two · docs/decisions/core.md"]
    found = _check_decisions().problems(_decisions(tmp_path, index, GOOD_ENTRIES))
    assert found == ["DECISIONS.md: 2 title 'Two' != heading 'Two.'"]


# The 500-line limit (scripts/check_line_limit.py, run by `just lint`).


def test_the_repo_is_within_the_line_limit() -> None:
    assert _script("check_line_limit").oversized(TESTS_DIR.parents[1]) == []


def test_a_rust_file_over_the_limit_fails(tmp_path: Path) -> None:
    folder = tmp_path / "desktop" / "src-tauri" / "src"
    folder.mkdir(parents=True)
    (folder / "short.rs").write_text("fn a() {}\n" * 500, encoding="utf-8")
    (folder / "long.rs").write_text("fn a() {}\n" * 501, encoding="utf-8")
    found = _script("check_line_limit").oversized(tmp_path)
    assert found == [("desktop/src-tauri/src/long.rs", 501)]


# Patches of shared modules (scripts/check_test_patches.py, run by `just lint`).


def test_no_test_patches_a_shared_module() -> None:
    assert _script("check_test_patches").violations(TESTS_DIR.parents[1]) == []


def test_each_way_of_patching_a_shared_module_fails(tmp_path: Path) -> None:
    tests = tmp_path / "daemon" / "tests"
    tests.mkdir(parents=True)
    (tmp_path / "daemon" / "src" / "spoolhq" / "secrets").mkdir(parents=True)
    (tmp_path / "daemon" / "src" / "spoolhq" / "git").mkdir()
    (tmp_path / "daemon" / "src" / "spoolhq" / "git" / "runner.py").write_text("", encoding="utf-8")
    (tests / "test_x.py").write_text(
        "import subprocess\nimport sys\n"
        "def test(monkeypatch, runner):\n"
        '    monkeypatch.setattr(subprocess, "run", None)\n'
        '    monkeypatch.setattr(runner.time, "sleep", None)\n'
        '    monkeypatch.setattr("sys.frozen", True, raising=False)\n'
        '    monkeypatch.setattr("spoolhq.git.runner.shutil.which", None)\n'
        '    monkeypatch.setattr(sys, "stdout", None)\n'  # allowed: the process's own output
        '    monkeypatch.setattr("spoolhq.secrets.store.KEY", 1)\n'  # ours, not stdlib secrets
        '    monkeypatch.setattr(runner, "_spawn", None)\n',  # a name inside the module: fine
        encoding="utf-8",
    )
    found = _script("check_test_patches").violations(tmp_path)
    assert [line.split(": ", 1)[1] for line in found] == [
        f"patches {target} for the whole process"
        for target in ("subprocess.run", "time.sleep", "sys.frozen", "shutil.which")
    ]


# Who opens a project's plan (scripts/check_plan_access.py, run by `just lint`).


def test_no_code_opens_a_plan_by_its_path() -> None:
    assert _script("check_plan_access").violations(TESTS_DIR.parents[1]) == []


def test_each_way_of_opening_a_plan_by_its_path_fails(tmp_path: Path) -> None:
    services = tmp_path / "daemon" / "src" / "spoolhq" / "services"
    code = (
        "from spoolhq.services.projects.errors import FILE_NAME\n"
        "from spoolhq.services.projects.folders import project_dir\n"
        'SPEC = "CONTEXT.md"\n'
        "def use(projects_dir, name, folder, tickets, settings):\n"
        "    settings.projects_dir / name\n"
        "    folder / FILE_NAME\n"
        "    folder / SPEC\n"
        '    folder / "tickets"\n'
        '    folder.joinpath("tickets/T01-a.md")\n'
        "    tickets.find_ticket_file(name)\n"
        '    folder / "plan.json"\n'  # run data: fine
    )
    for package in ("projects", "tickets", "planner"):
        (services / package).mkdir(parents=True)
        (services / package / "x.py").write_text(code, encoding="utf-8")
    found = _script("check_plan_access").violations(tmp_path)
    by_path = "opens the plan's {} by its path"
    assert [line.removeprefix("daemon/src/spoolhq/services/") for line in sorted(found)] == sorted(
        [
            "tickets/x.py:2: uses project_dir",
            "planner/x.py:2: uses project_dir",
            "planner/x.py:5: joins a path onto the projects folder",
            f"planner/x.py:6: {by_path.format('project.yaml')}",
            f"planner/x.py:7: {by_path.format('CONTEXT.md')}",
            f"planner/x.py:8: {by_path.format('tickets')}",
            f"planner/x.py:9: {by_path.format('tickets/T01-a.md')}",
            "planner/x.py:10: uses find_ticket_file",
        ]
    )


# Plan.md and docs/plan/ (scripts/check_plan.py, run by `just lint`).


def _ticket(tid: str, estimate: str = "2", done_when: bool = True) -> str:
    body = f"### {tid} · Title\n\nPurpose. *Depends on: — · {estimate} h*\n\n- Scope.\n"
    return body + ("\nDone when:\n\n- [ ] Done\n" if done_when else "")


def _plan(
    root: Path,
    rows: list[tuple[str, str, str]],
    files: dict[str, str] | None = None,
    stated: tuple[int, str] | None = None,
    critical: str = "T01 → T02",
) -> Path:
    """A Plan.md with `rows` of (id, depends, estimate) and docs/plan/<name> files."""
    total = sum(float(est) for _, _, est in rows)
    count, hours = stated or (len(rows), f"{total:g}")
    table = "".join(
        f"| [{tid}](docs/plan/{tid}-title.md) | Title | 5 Release | {dep} | {est} |\n"
        for tid, dep, est in rows
    )
    (root / "Plan.md").write_text(
        f"# Plan\n\nv1 is **{count} tickets in 6 phases, about {hours} hours**.\n\n"
        "| ID | Ticket | Phase | Depends on | Est. \\[h\\] |\n| --- | --- | --- | --- | --- |\n"
        f"{table}|  | **Total** |  |  | **{hours}** |\n\n"
        f"Critical path, if tickets ran in parallel: {critical} (4 h).\n",
        encoding="utf-8",
    )
    (root / "PROGRESS.md").write_text("# Progress\n\n## What exists\n\nStuff.\n", "utf-8")
    folder = root / "docs" / "plan"
    folder.mkdir(parents=True)
    if files is None:
        files = {f"{tid}-title.md": _ticket(tid, est) for tid, _, est in rows}
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    return root


GOOD_ROWS = [("T01", "—", "2"), ("T02", "T01", "2")]


def _check_plan(root: Path) -> list[str]:
    found: list[str] = _script("check_plan").problems(root)
    return found


def test_the_repo_plan_is_consistent() -> None:
    assert _check_plan(TESTS_DIR.parents[1]) == []


def test_a_consistent_plan_passes(tmp_path: Path) -> None:
    assert _check_plan(_plan(tmp_path, GOOD_ROWS)) == []


def test_a_row_with_no_file_fails(tmp_path: Path) -> None:
    root = _plan(tmp_path, GOOD_ROWS, files={"T01-title.md": _ticket("T01")})
    assert _check_plan(root) == ["Plan.md: T02 has no docs/plan/T02-*.md file"]


def test_a_file_with_no_row_fails(tmp_path: Path) -> None:
    files = {f"{tid}-title.md": _ticket(tid) for tid in ("T01", "T02", "T03")}
    root = _plan(tmp_path, GOOD_ROWS, files=files)
    assert _check_plan(root) == ["docs/plan/T03-title.md: T03 has no row in Plan.md"]


def test_two_files_sharing_a_prefix_fail(tmp_path: Path) -> None:
    files = {f"{tid}-title.md": _ticket(tid) for tid in ("T01", "T02")}
    root = _plan(tmp_path, GOOD_ROWS, files={**files, "T02-old-title.md": _ticket("T02")})
    assert "docs/plan: T02 has 2 files: T02-old-title.md, T02-title.md" in _check_plan(root)


def test_an_id_listed_twice_fails(tmp_path: Path) -> None:
    root = _plan(tmp_path, [*GOOD_ROWS, ("T02", "T01", "2")], stated=(2, "6"))
    assert "Plan.md: T02 is listed 2 times" in _check_plan(root)


def test_a_file_estimate_that_differs_from_its_row_fails(tmp_path: Path) -> None:
    files = {"T01-title.md": _ticket("T01"), "T02-title.md": _ticket("T02", "3.5")}
    root = _plan(tmp_path, GOOD_ROWS, files=files)
    assert _check_plan(root) == ["T02: file estimate 3.5 h != Plan.md row 2 h"]


def test_a_stated_total_that_differs_from_the_column_fails(tmp_path: Path) -> None:
    root = _plan(tmp_path, GOOD_ROWS, stated=(2, "5"))
    assert "Plan.md: Total row says 5 h, Est. column sums to 4 h" in _check_plan(root)


def test_a_stated_count_that_differs_from_the_rows_fails(tmp_path: Path) -> None:
    root = _plan(tmp_path, GOOD_ROWS, stated=(3, "4"))
    assert _check_plan(root) == ["Plan.md: overview says 3 tickets, table has 2"]


def test_a_critical_path_naming_an_unknown_id_fails(tmp_path: Path) -> None:
    root = _plan(tmp_path, GOOD_ROWS, critical="T01 → T09")
    assert _check_plan(root) == ["Plan.md: critical path names T09, which has no row"]


def test_a_depends_cell_naming_an_unknown_id_fails(tmp_path: Path) -> None:
    root = _plan(tmp_path, [("T01", "—", "2"), ("T02", "T01, T08", "2")])
    assert _check_plan(root) == ["Plan.md: T02 depends on T08, which has no row"]


def test_a_file_missing_its_done_when_fails(tmp_path: Path) -> None:
    files = {"T01-title.md": _ticket("T01"), "T02-title.md": _ticket("T02", done_when=False)}
    root = _plan(tmp_path, GOOD_ROWS, files=files)
    assert _check_plan(root) == ["T02: no `Done when:` checklist"]


def test_a_file_missing_its_purpose_and_scope_fails(tmp_path: Path) -> None:
    files = {"T01-title.md": _ticket("T01"), "T02-title.md": "### T02 · Title\n\nDone when:\n"}
    found = _check_plan(_plan(tmp_path, GOOD_ROWS, files=files))
    assert "T02: no purpose line ending in `*Depends on: … · N h*`" in found
    assert "T02: no scope bullets before `Done when:`" in found


# PROGRESS.md's short entries (also scripts/check_plan.py).

SIX = [(f"T0{n}", "—", "2") for n in range(1, 7)]
WITH_NOTES = {f"{tid}-title.md": _ticket(tid) + "\n## Progress\n\nFull note.\n" for tid, *_ in SIX}


def _entry(heading: str, words: int = 10, link: str = "") -> str:
    """A `## heading` entry of `words` words below it, the last one being `link`."""
    link = link or f"docs/plan/{heading[:3]}-title.md"
    return f"\n## {heading}\n\n{'word ' * (words - 1)}{link}\n"


def _notes(root: Path, entries: list[str], files: dict[str, str] | None = None) -> Path:
    _plan(root, SIX, files=WITH_NOTES if files is None else files, critical="T01")
    (root / "PROGRESS.md").write_text(
        "# Progress\n\n## What exists\n\nStuff.\n" + "".join(entries), encoding="utf-8"
    )
    return root


FIVE = [_entry(f"T0{n} · Title") for n in range(1, 6)]


def test_five_short_linked_entries_pass(tmp_path: Path) -> None:
    assert _check_plan(_notes(tmp_path, FIVE)) == []


def test_a_surviving_archive_fails(tmp_path: Path) -> None:
    root = _notes(tmp_path, FIVE)
    (root / "docs" / "progress-archive.md").write_text("# Progress archive\n", "utf-8")
    assert _check_plan(root) == [
        "docs/progress-archive.md exists; delete it: full notes live in each ticket's file"
    ]


def test_a_sixth_entry_fails(tmp_path: Path) -> None:
    root = _notes(tmp_path, [*FIVE, _entry("T06 · Title")])
    assert _check_plan(root) == [
        "PROGRESS.md has 6 entries, at most 5; delete the oldest, 'T01 · Title'"
    ]


def test_an_entry_of_81_words_fails(tmp_path: Path) -> None:
    root = _notes(tmp_path, [_entry("T01 · Title", words=81)])
    assert _check_plan(root) == ["PROGRESS.md: 'T01 · Title' has 81 words, at most 80"]


def test_an_entry_of_exactly_80_words_passes(tmp_path: Path) -> None:
    assert _check_plan(_notes(tmp_path, [_entry("T01 · Title", words=80)])) == []


def test_an_entry_whose_ticket_has_no_progress_section_fails(tmp_path: Path) -> None:
    root = _notes(tmp_path, FIVE, files={**WITH_NOTES, "T03-title.md": _ticket("T03")})
    assert _check_plan(root) == [
        "PROGRESS.md: 'T03 · Title': docs/plan/T03-title.md has no `## Progress` section"
    ]


def test_an_entry_whose_ticket_has_no_plan_file_fails(tmp_path: Path) -> None:
    root = _notes(tmp_path, [_entry("T09 · Title")])
    assert _check_plan(root) == [
        "PROGRESS.md: 'T09 · Title' names T09, which has no docs/plan file"
    ]


def test_an_entry_not_linking_its_ticket_file_fails(tmp_path: Path) -> None:
    root = _notes(tmp_path, [_entry("T01 · Title", link="docs/plan/T02-title.md")])
    assert _check_plan(root) == ["PROGRESS.md: 'T01 · Title' doesn't link docs/plan/T01-title.md"]


def test_an_unticketed_entry_linking_unticketed_md_passes(tmp_path: Path) -> None:
    files = {f"{tid}-title.md": _ticket(tid) for tid, *_ in SIX}  # no `## Progress` anywhere
    root = _notes(tmp_path, [_entry("App launch test", link="docs/plan/unticketed.md")], files)
    assert _check_plan(root) == []


def test_an_entry_naming_no_ticket_and_not_linking_unticketed_md_fails(tmp_path: Path) -> None:
    root = _notes(tmp_path, [_entry("App launch test", link="docs/x.md")])
    assert _check_plan(root) == [
        "PROGRESS.md: 'App launch test' names no ticket; link docs/plan/unticketed.md"
    ]


def test_a_ticket_entry_mentioning_unticketed_md_still_needs_its_progress_section(
    tmp_path: Path,
) -> None:
    files = {**WITH_NOTES, "T01-title.md": _ticket("T01")}
    entry = _entry("T01 · Title", link="docs/plan/T01-title.md docs/plan/unticketed.md")
    assert _check_plan(_notes(tmp_path, [entry], files)) == [
        "PROGRESS.md: 'T01 · Title': docs/plan/T01-title.md has no `## Progress` section"
    ]


# The sidecar build (scripts/build_sidecar.py, docs/packaging.md).


def _build_sidecar() -> Any:
    return _script("build_sidecar")


def test_pyinstaller_leaves_out_devtools_and_takes_the_package_data() -> None:
    args = _build_sidecar().pyinstaller_args("spoolhq-x86_64-unknown-linux-gnu")
    assert "--exclude-module=spoolhq.devtools" in args
    assert "--onefile" in args
    data = [arg for arg in args if arg.startswith("--add-data=")]
    assert len(data) == 3
    assert any(arg.endswith("spoolhq/templates") for arg in data)
    assert any(arg.endswith("spoolhq/services/context/prompts") for arg in data)
    # The shipped model list (T82): the update feed refreshes it with the app.
    assert any(arg.endswith("spoolhq/services/agents/catalog") for arg in data)
    assert not any("devtools" in arg for arg in data)
    assert not any(arg.startswith("--collect-submodules=spoolhq") for arg in args)


def test_forbidden_entries_find_devtools_modules_and_scenarios() -> None:
    listing = "\n".join(
        [
            " spoolhq.cli.main",
            " spoolhq.devtools.fake_runner",
            " spoolhq/devtools/scenarios/happy.json",
            " spoolhq/templates/fastapi-react/copier.yml",
        ]
    )
    assert _build_sidecar().forbidden_entries(listing) == [
        "spoolhq.devtools.fake_runner",
        "spoolhq/devtools/scenarios/happy.json",
    ]
    assert _build_sidecar().forbidden_entries(" spoolhq.cli.main\n") == []


def test_binary_names_follow_the_sidecar_convention() -> None:
    linux = _build_sidecar().binary_path("x86_64-unknown-linux-gnu")
    windows = _build_sidecar().binary_path("x86_64-pc-windows-msvc")
    assert linux.name == "spoolhq-x86_64-unknown-linux-gnu"
    assert windows.name == "spoolhq-x86_64-pc-windows-msvc.exe"
    assert linux.parent.parts[-3:] == ("desktop", "src-tauri", "binaries")


# The release helpers (scripts/release.py, docs/packaging.md).

REPO = TESTS_DIR.parents[1]


# Loaded once, so ReleaseError is one class across the tests.
release = _script("release")
VERSIONED = ("daemon/pyproject.toml", "desktop/package.json", "desktop/src-tauri/tauri.conf.json")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A copy of the three versioned files."""
    for path in VERSIONED:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / path, tmp_path / path)
    return tmp_path


def _minisign(key_id: bytes, extra: bytes) -> str:
    """A Tauri-style base64 public key or signature with the given key id."""
    line = base64.b64encode(b"Ed" + key_id + extra).decode()
    return base64.b64encode(f"untrusted comment: x\n{line}\n".encode()).decode()


def test_set_version_updates_all_three_files(root: Path) -> None:
    release.set_version(root, "0.1.0")
    assert set(release.versions(root).values()) == {"0.1.0"}
    assert json.loads((root / "desktop/package.json").read_text("utf-8"))["version"] == "0.1.0"
    conf = json.loads((root / "desktop/src-tauri/tauri.conf.json").read_text("utf-8"))
    assert conf["version"] == "0.1.0"
    # Only the package's own version changes, not a dependency's or the tool versions.
    pyproject = (root / "daemon/pyproject.toml").read_text("utf-8")
    assert pyproject.count('version = "0.1.0"') == 1
    assert release.app_version(root) == "0.1.0"


def test_set_version_refuses_a_non_semver(root: Path) -> None:
    with pytest.raises(release.ReleaseError, match="isn't x.y.z"):
        release.set_version(root, "v0.1")


def test_a_tag_that_doesnt_match_the_app_version_fails(root: Path) -> None:
    release.set_version(root, "0.0.9")
    with pytest.raises(
        release.ReleaseError, match="^Tag v0.1.0 doesn't match the app version 0.0.9$"
    ):
        release.check_tag(root, "v0.1.0")


def test_versions_that_differ_fail(root: Path) -> None:
    release.set_version(root, "0.1.0")
    package = root / "desktop/package.json"
    package.write_text(package.read_text("utf-8").replace('"0.1.0"', '"0.0.9"', 1), "utf-8")
    with pytest.raises(release.ReleaseError, match="The app versions differ"):
        release.check_tag(root, "v0.1.0")


def test_a_matching_tag_needs_the_public_key(root: Path) -> None:
    conf_path = root / "desktop/src-tauri/tauri.conf.json"
    conf = json.loads(conf_path.read_text("utf-8"))
    conf["version"] = "0.1.0"
    for key in ("", _minisign(b"k" * 8, b"p" * 32)):
        conf["plugins"]["updater"]["pubkey"] = key
        conf_path.write_text(json.dumps(conf, indent=2), "utf-8")
        release.set_version(root, "0.1.0")
        if key:
            with pytest.raises(release.ReleaseError, match="Use an annotated tag"):
                release.check_tag(root, "v0.1.0")
        else:
            with pytest.raises(release.ReleaseError, match="Put the update public key"):
                release.check_tag(root, "v0.1.0")


ANNOTATE = 'Use an annotated tag with release notes: git tag -a v0.1.0 -m "…"'


def test_a_tag_without_a_message_fails_with_how_to_annotate() -> None:
    for kind, message in [("commit", "the commit's message\n"), ("tag", " \n"), ("", "")]:
        with pytest.raises(release.ReleaseError) as raised:
            release.check_annotated("v0.1.0", kind, message)
        assert str(raised.value) == ANNOTATE
    release.check_annotated("v0.1.0", "tag", "First release\n")


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)  # noqa: S603, S607


def test_the_tag_message_is_read_from_git(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _git(
        tmp_path,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "c",
    )
    _git(tmp_path, "tag", "v0.1.0")
    _git(
        tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v0.2.0", "-m", "Notes"
    )
    assert release.tag_message(tmp_path, "v0.1.0")[0] == "commit"
    kind, message = release.tag_message(tmp_path, "v0.2.0")
    assert (kind, message.strip()) == ("tag", "Notes")


def _artifact(folder: Path, name: str, signature: str | None) -> Path:
    path = folder / name
    path.write_bytes(b"bundle")
    if signature is not None:
        path.with_name(name + ".sig").write_text(signature + "\n", "utf-8")
    return path


def test_feed_lists_each_platform_with_its_url_and_signature(tmp_path: Path) -> None:
    artifacts = {
        "linux-x86_64": _artifact(tmp_path, "SpoolHQ_0.1.0_amd64.AppImage", "sig-linux"),
        "windows-x86_64": _artifact(tmp_path, "SpoolHQ_0.1.0_x64-setup.exe", "sig-win"),
    }
    data = release.feed("0.1.0", "Notes", "2026-11-23T10:00:00Z", artifacts)
    download = "https://github.com/ATOM43/Spoolhq/releases/download/v0.1.0/"
    assert data == {
        "version": "0.1.0",
        "notes": "Notes",
        "pub_date": "2026-11-23T10:00:00Z",
        "minimum_version": "",
        "platforms": {
            "linux-x86_64": {
                "signature": "sig-linux",
                "url": download + "SpoolHQ_0.1.0_amd64.AppImage",
            },
            "windows-x86_64": {
                "signature": "sig-win",
                "url": download + "SpoolHQ_0.1.0_x64-setup.exe",
            },
        },
    }


def test_feed_without_a_signature_fails(tmp_path: Path) -> None:
    artifact = _artifact(tmp_path, "SpoolHQ_0.1.0_x64-setup.exe", None)
    with pytest.raises(release.ReleaseError, match="No signature for SpoolHQ_0.1.0_x64-setup"):
        release.feed("0.1.0", "", "2026-11-23T10:00:00Z", {"windows-x86_64": artifact})


def test_collect_names_the_mac_update_by_architecture(root: Path) -> None:
    bundle = root / "desktop/src-tauri/target/release/bundle"
    (bundle / "macos").mkdir(parents=True)
    (bundle / "dmg").mkdir()
    _artifact(bundle / "macos", "SpoolHQ.app.tar.gz", "sig-mac")
    _artifact(bundle / "dmg", "SpoolHQ_0.0.0_aarch64.dmg", None)
    feed_path = release.collect(root, "aarch64-apple-darwin", root / "dist")
    assert sorted(path.name for path in (root / "dist").iterdir()) == [
        "SpoolHQ_0.0.0_aarch64.app.tar.gz",
        "SpoolHQ_0.0.0_aarch64.app.tar.gz.sig",
        "SpoolHQ_0.0.0_aarch64.dmg",
        "latest-darwin-aarch64.json",
    ]
    entry = json.loads(feed_path.read_text("utf-8"))["platforms"]["darwin-aarch64"]
    assert entry["url"].endswith("/v0.0.0/SpoolHQ_0.0.0_aarch64.app.tar.gz")
    assert entry["signature"] == "sig-mac"


def test_collect_fails_when_an_installer_is_missing(root: Path) -> None:
    (root / "desktop/src-tauri/target/release/bundle/nsis").mkdir(parents=True)
    with pytest.raises(release.ReleaseError, match="Expected one nsis/\\*-setup.exe"):
        release.collect(root, "x86_64-pc-windows-msvc", root / "dist")


def _part(key: str, version: str = "0.1.0") -> dict[str, Any]:
    return {
        "version": version,
        "notes": "",
        "pub_date": "x",
        "minimum_version": "",
        "platforms": {key: {"url": f"https://x/{key}", "signature": "s"}},
    }


def test_merge_combines_platforms_and_sets_the_notes() -> None:
    data = release.merge([_part("linux-x86_64"), _part("darwin-aarch64")], "Notes", "now")
    assert set(data["platforms"]) == {"linux-x86_64", "darwin-aarch64"}
    assert data["notes"] == "Notes"
    assert data["pub_date"] == "now"
    with pytest.raises(release.ReleaseError, match="Feeds for versions"):
        release.merge([_part("linux-x86_64"), _part("darwin-aarch64", "0.2.0")], "", "now")


def test_check_feed_needs_each_platform_signed_by_the_configured_key() -> None:
    key = _minisign(b"A" * 8, b"p" * 32)
    data = _part("linux-x86_64")
    data["platforms"]["linux-x86_64"]["signature"] = _minisign(b"A" * 8, b"s" * 64)
    release.check_feed(data, ["linux-x86_64"], key)
    release.check_feed(data, ["linux-x86_64"], "")
    with pytest.raises(release.ReleaseError, match="no URL and signature for windows-x86_64"):
        release.check_feed(data, ["windows-x86_64"], key)
    with pytest.raises(release.ReleaseError, match="isn't signed by the key"):
        release.check_feed(data, ["linux-x86_64"], _minisign(b"B" * 8, b"p" * 32))


# The glibc check for the Linux build (scripts/check_glibc.py, docs/packaging.md).

check_glibc = _script("check_glibc")


def _elf(path: Path, *versions: str) -> Path:
    """A stand-in binary: the ELF magic and the version names a linker would leave."""
    names = b"\0".join(f"GLIBC_{v}".encode() for v in versions)
    path.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 32 + b"libc.so.6\0" + names + b"\0")
    return path


def test_the_glibc_check_passes_a_binary_needing_2_31(tmp_path: Path, capsys: Any) -> None:
    _elf(tmp_path / "spoolhq", "2.2.5", "2.17", "2.31")
    (tmp_path / "notes.txt").write_text("GLIBC_2.99 in a text file is ignored", "utf-8")
    assert check_glibc.main(["2.35", str(tmp_path)]) == 0
    assert "highest glibc needed: 2.31 (limit 2.35)" in capsys.readouterr().out


def test_the_glibc_check_fails_a_binary_needing_2_39(tmp_path: Path, capsys: Any) -> None:
    _elf(tmp_path / "old", "2.31")
    _elf(tmp_path / "new", "2.34", "2.39")
    assert check_glibc.main(["2.35", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "new needs glibc 2.39" in err
    assert "old" not in err.replace(str(tmp_path), "")


def test_the_glibc_check_fails_when_it_finds_no_binary(tmp_path: Path) -> None:
    assert check_glibc.main(["2.35", str(tmp_path)]) == 1


# The launch test of the built app (scripts/smoke_app.py, docs/packaging.md).

smoke_app = _script("smoke_app")


class _App:
    def __init__(self, code: int | None = None) -> None:
        self.code = code

    def poll(self) -> int | None:
        return self.code


def _healthy() -> object:
    return {"status": "ok", "service": "spoolhq"}


def _silent() -> object:
    raise ConnectionRefusedError


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(smoke_app, "POLL_S", 0.01)


def test_the_launch_test_passes_a_clean_run(fast: None, capsys: Any) -> None:
    app = _App()
    smoke_app.wait_for_health(app, lambda: "log line", _healthy, timeout=1)
    smoke_app.stay_alive(app, lambda: "log line", seconds=0.05)
    gone = iter([{7: "spoolhq"}, {}])
    smoke_app.wait_for_cleanup({1}, lambda: next(gone), timeout=1)
    out = capsys.readouterr().out
    assert "ok   GET /api/health" in out
    assert "ok   no SpoolHQ process left" in out


def test_the_launch_test_fails_an_early_exit(fast: None) -> None:
    with pytest.raises(smoke_app.SmokeError, match="^the app exited early with code 101$"):
        smoke_app.wait_for_health(_App(101), lambda: "", _silent, timeout=1)


def test_the_launch_test_fails_a_panic(fast: None) -> None:
    output = "thread 'main' panicked at src/lib.rs:1:1:\nNo rustls crypto provider"
    with pytest.raises(smoke_app.SmokeError, match="^the app panicked$"):
        smoke_app.wait_for_health(_App(), lambda: output, _healthy, timeout=1)
    with pytest.raises(smoke_app.SmokeError, match="^the app panicked$"):
        smoke_app.stay_alive(_App(), lambda: output, seconds=0.05)


def test_the_launch_test_fails_without_health(fast: None) -> None:
    with pytest.raises(
        smoke_app.SmokeError, match=r"^no answer from GET /api/health within 0\.05 s$"
    ):
        smoke_app.wait_for_health(_App(), lambda: "", _silent, timeout=0.05)


def test_the_launch_test_fails_another_service(fast: None) -> None:
    with pytest.raises(
        smoke_app.SmokeError, match="^GET /api/health answered service 'other', not \"spoolhq\"$"
    ):
        smoke_app.wait_for_health(_App(), lambda: "", lambda: {"service": "other"}, timeout=1)


def test_the_launch_test_fails_leftover_processes(fast: None) -> None:
    left = {1: "spoolhq", 42: "spoolhq-desktop"}
    with pytest.raises(
        smoke_app.SmokeError,
        match=r"^SpoolHQ processes still running after 0\.05 s: spoolhq-desktop \(42\)$",
    ):
        smoke_app.wait_for_cleanup({1}, lambda: left, timeout=0.05)


def test_the_launch_test_lists_spoolhq_processes() -> None:
    # This test runs in Python, so none of the listed processes is this one.
    assert all("spoolhq" in name.lower() for name in smoke_app.spoolhq_processes().values())


# The benchmark score (scripts/bench_score.py, docs/benchmarks/README.md).

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="4">
<testcase classname="suite.test_a" name="test_one"><properties>
<property name="req" value="R01,R02" /><property name="import_s" value="0.5" />
</properties></testcase>
<testcase classname="suite.test_a" name="test_two"><properties>
<property name="req" value="R02" /></properties>
<failure message="boom">assert 1 == 2</failure></testcase>
<testcase classname="suite.test_b" name="test_three"><properties>
<property name="req" value="R10" /></properties>
<error message="setup">NotImplementedError</error></testcase>
<testcase classname="suite.test_b" name="test_four"><properties>
<property name="req" value="R10" /></properties><skipped message="no" /></testcase>
</testsuite></testsuites>
"""


def _bench_score() -> Any:
    return _script("bench_score")


def test_bench_score_reads_the_suite_report_by_requirement(tmp_path: Path) -> None:
    score = _bench_score()
    (tmp_path / "suite.xml").write_text(JUNIT, encoding="utf-8")
    cases = score.read_junit(tmp_path / "suite.xml")
    assert [c.outcome for c in cases] == ["passed", "failed", "error", "skipped"]
    assert cases[0].reqs == ("R01", "R02") and cases[0].props == {"import_s": "0.5"}
    assert score.by_requirement(cases) == {"R01": (1, 1), "R02": (1, 2), "R10": (0, 2)}


def _fake_run_log(workspace: Path) -> None:
    from spoolhq.services.runs.db import connect

    conn = connect(workspace)
    t = "2026-11-28T10:{:02d}:00.000Z".format
    runs = [  # id, ticket, kind, status, start, end
        (1, "plan", "plan", "done", t(0), t(2)),
        (2, "T01", "ticket", "done", t(2), t(5)),
        (3, "T02", "ticket", "done", t(5), t(15)),
        (4, "T03", "ticket", "blocked", t(15), t(20)),
    ]
    attempts = [  # run, ticket, number, status, input, output, cost (micro-USD)
        (1, "plan", 1, "approved", 1000, 100, 500_000),
        (2, "T01", 1, "approved", 2000, 200, 250_000),
        (3, "T02", 1, "gates_failed", 3000, 300, 250_000),
        (3, "T02", 2, "changes_requested", 100, 10, None),
        (3, "T02", 3, "approved", 100, 10, None),
        (4, "T03", 1, "needs_human", 10, 1, None),
    ]
    events = [
        (3, "log", {"message": "approved by the user", "approved_attempt": 5}),
        (4, "run.status", {"from": "running", "to": "blocked", "reason": "needs a person"}),
        (4, "log", {"message": "unblocked by the user", "user_note": "go"}),
        (1, "run.status", {"from": "running", "to": "blocked", "reason": "plan runs don't count"}),
    ]
    for run_id, ticket, kind, status, start, end in runs:
        conn.execute(
            "INSERT INTO runs (id, ticket_id, kind, status, daemon_instance, started_at, ended_at)"
            " VALUES (?, ?, ?, ?, 'x', ?, ?)",
            (run_id, ticket, kind, status, start, end),
        )
    for run_id, ticket, number, status, tokens_in, tokens_out, cost in attempts:
        conn.execute(
            "INSERT INTO attempts (run_id, ticket_id, number, kind, status, dir, input_tokens,"
            " output_tokens, cost_micro_usd, started_at)"
            " VALUES (?, ?, ?, 'initial', ?, 'd', ?, ?, ?, ?)",
            (run_id, ticket, number, status, tokens_in, tokens_out, cost, t(0)),
        )
    for run_id, kind, payload in events:
        conn.execute(
            "INSERT INTO events (run_id, ts, kind, payload) VALUES (?, ?, ?, ?)",
            (run_id, t(0), kind, json.dumps(payload)),
        )
    conn.close()


def test_bench_score_reads_the_process_numbers_from_the_run_log(tmp_path: Path) -> None:
    score = _bench_score()
    _fake_run_log(tmp_path)
    p = score.process_numbers(tmp_path)
    assert (p.tickets, p.done, p.first_try) == (3, 2, 1)
    assert p.retries == {"T01": 0, "T02": 2, "T03": 0}
    assert p.verdicts == {"approved": 2, "changes_requested": 1, "needs_human": 1}
    assert p.blocked == ["T03"]
    assert (p.approvals, p.unblocks, p.rejections) == (1, 1, 0)
    assert (p.input_tokens, p.output_tokens) == (6210, 621)
    assert p.cost_usd == pytest.approx(1.0)
    assert (p.run_seconds, p.wall_seconds) == (1200.0, 1200.0)


def test_bench_score_summary_has_the_totals(tmp_path: Path) -> None:
    score = _bench_score()
    (tmp_path / "suite.xml").write_text(JUNIT, encoding="utf-8")
    _fake_run_log(tmp_path)
    checks = [
        score.Check("hidden suite", "pytest", False, 1.0, "suite output"),
        score.Check("lint", "make lint", True, 2.0, ""),
        score.Check("tests", "make test", False, 3.0, "1 failed"),
    ]
    sizes = (12, ["big.py: 600 lines, over the 500-line limit"])
    cases = score.read_junit(tmp_path / "suite.xml")
    text = score.render("app", cases, checks, 91.5, sizes, score.process_numbers(tmp_path))
    for line in (
        "**Hidden suite: 1 of 4 tests passed (25.0%)**; 1 failed, 1 error, 1 skipped",
        "| R02 | 1 | 2 |",
        "| import_s | 0.5 |",
        "| lint | pass | 2.0 s | `make lint` |",
        "| tests | FAIL | 3.0 s | `make test` |",
        "- Coverage: 91.5%",
        "- Files over 500 lines: 1 of 12",
        "- Tickets: 3 run, 2 done, 1 passed first try",
        "- Retries: 2 (T02 2)",
        "- Blocked tickets: 1 (T03)",
        "- User approvals: 1; unblocks: 1; rejections: 0",
        "- Tokens: 6210 in (0 from cache), 621 out; cost $1.00",
        "- Time: 20.0 min in runs, 20.0 min first to last",
        "- failed: `suite.test_a::test_two` (R02)",
    ):
        assert line in text, line
    assert "hidden suite |" not in text  # the suite is scored above, not as a health check
    assert "suite output" not in text  # its report was read, so its output isn't needed


def test_bench_score_reads_a_coverage_total() -> None:
    score = _bench_score()
    output = "Name  Stmts  Miss  Cover\napp/x.py  10  1  90%\nTOTAL  120  6  95%\n"
    assert score.coverage_percent(output) == 95.0
    assert score.coverage_percent("3 passed") is None


@pytest.mark.integration
def test_bench_score_runs_a_suite_and_the_apps_commands(tmp_path: Path) -> None:
    score = _bench_score()
    app, suite = tmp_path / "app", tmp_path / "suite"
    app.mkdir()
    suite.mkdir()
    (app / "big.py").write_text("x = 1\n" * 501, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=app, check=True)  # noqa: S607
    subprocess.run(["git", "add", "big.py"], cwd=app, check=True)  # noqa: S607
    (suite / "test_s.py").write_text(
        "import os\n"
        "def test_app(record_property):\n"
        "    record_property('req', 'R01')\n"
        "    assert os.path.isdir(os.environ['BENCH_APP'])\n",
        encoding="utf-8",
    )
    out = tmp_path / "score.md"
    py = Path(sys.executable).as_posix()
    argv = [str(app), str(tmp_path / "adapter.py"), str(suite), "--out", str(out)]
    argv += ["--lint", f"{py} -c pass", "--test", f"{py} -c 'print(\"TOTAL 9 1 88%\")'"]
    assert score.main(argv) == 0
    text = out.read_text(encoding="utf-8")
    assert "**Hidden suite: 1 of 1 tests passed (100.0%)**" in text
    assert "| R01 | 1 | 1 |" in text
    assert "- Coverage: 88%" in text
    assert "- Files over 500 lines: 1 of 1" in text


# Waiting for CI (scripts/ci_wait.py, `just ci-wait`, DECISIONS 560).

CI_SHA = "c2f56aaf409dcaf9f88d53781d4081dd77b43b6d"


ci_wait = _script("ci_wait")


class FakeGh:
    """Runs whose status changes per poll: ``states[id]`` is a list of (status,
    conclusion) for successive views; ``appear[id]`` is the poll it is first listed at."""

    def __init__(self, states: dict[int, list[tuple[str, str]]], appear: dict[int, int]):
        self.states, self.appear = states, appear
        self.polls = 0
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> str:
        self.calls.append(args)
        if "--status" in args:  # the last finished "Other systems" run
            return "[]"
        if args[:2] == ["run", "list"]:
            assert args[args.index("--commit") + 1] == CI_SHA  # always the full SHA
            assert args[args.index("--event") + 1] == "push"
            self.polls += 1
            ids = [i for i, at in self.appear.items() if at <= self.polls]
            return json.dumps([{"databaseId": i} for i in ids])
        run_id = int(args[2])
        history = self.states[run_id]
        status, conclusion = history.pop(0) if len(history) > 1 else history[0]
        job = {"name": f"job {run_id} (windows-latest)", "conclusion": conclusion}
        return json.dumps(
            {"name": f"W{run_id}", "status": status, "conclusion": conclusion, "jobs": [job]}
        )


def _ci_wait(gh: FakeGh, timeout_s: float = 3600) -> Any:
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    return ci_wait.wait(
        gh,
        lambda: ci_wait.run_ids(gh, CI_SHA, "--event", "push"),
        timeout_s=timeout_s,
        sleep=sleep,
        clock=lambda: now[0],
    )


def test_ci_wait_waits_until_every_run_is_completed_and_picks_up_late_runs() -> None:
    running = ("in_progress", "")
    gh = FakeGh(
        {1: [running, running, ("completed", "success")], 2: [("completed", "failure")]},
        appear={1: 1, 2: 2},
    )
    views = _ci_wait(gh)
    assert {i: v["conclusion"] for i, v in views.items()} == {1: "success", 2: "failure"}
    lines, passed = ci_wait.report(views)
    assert not passed
    assert lines == [
        "W1: success (run 1)",
        "  job 1 (windows-latest): success",
        "W2: failure (run 2)",
        "  job 2 (windows-latest): failure",
    ]


def test_ci_wait_views_a_completed_run_once() -> None:
    gh = FakeGh({1: [("completed", "success")]}, appear={1: 1})
    _ci_wait(gh)
    assert sum(1 for call in gh.calls if call[:2] == ["run", "view"]) == 1


def test_ci_wait_no_runs_or_a_timeout_is_none() -> None:
    assert _ci_wait(FakeGh({}, appear={})) is None
    assert _ci_wait(FakeGh({1: [("in_progress", "")]}, appear={1: 1}), timeout_s=60) is None


@pytest.mark.parametrize(
    ("conclusion", "code"), [("success", 0), ("skipped", 0), ("failure", 1), ("cancelled", 1)]
)
def test_ci_wait_exit_code(
    conclusion: str, code: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_wait, "head_sha", lambda: CI_SHA)
    gh = FakeGh({1: [("completed", conclusion)]}, appear={1: 1})
    assert ci_wait.main([], gh=gh) == code
    assert f"W1: {conclusion} (run 1)" in capsys.readouterr().out


class FlakyGh(FakeGh):
    """One green run, but the calls numbered in ``failing`` (from 1) fail."""

    def __init__(self, failing: range):
        super().__init__({1: [("completed", "success")]}, appear={1: 1})
        self.failing = failing

    def __call__(self, args: list[str]) -> str:
        if len(self.calls) + 1 in self.failing:
            self.calls.append(args)
            raise ci_wait.GhError("HTTP 502: Bad Gateway")
        return super().__call__(args)


@pytest.mark.parametrize("call", [1, 2])  # `run list`, `run view`
def test_ci_wait_survives_a_failed_call(
    call: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_wait, "head_sha", lambda: CI_SHA)
    monkeypatch.setattr(ci_wait, "POLL_S", 0.0)
    assert ci_wait.main([], gh=FlakyGh(range(call, call + 1))) == 0
    assert "W1: success (run 1)" in capsys.readouterr().out


def test_ci_wait_gives_up_after_five_failures_in_a_row(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_wait, "head_sha", lambda: CI_SHA)
    monkeypatch.setattr(ci_wait, "POLL_S", 0.0)
    assert ci_wait.main([], gh=FlakyGh(range(1, 5))) == 0  # four are survived
    gh = FlakyGh(range(1, 100))
    assert ci_wait.main([], gh=gh) == 2
    assert len(gh.calls) == 5
    assert capsys.readouterr().err == "ci-wait: gh failed: HTTP 502: Bad Gateway\n"


def test_ci_wait_a_failed_gh_raises_its_own_error_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ci_wait, "tool", lambda name: sys.executable)
    with pytest.raises(ci_wait.GhError, match="^no such run$"):
        ci_wait.real_gh(["-c", "import sys; sys.exit('no such run')"])
    with pytest.raises(ci_wait.GhError, match=r"failed \(exit 4\)"):
        ci_wait.real_gh(["-c", "import sys; sys.exit(4)"])


class FakeOthers:
    """GitHub with one green push run (1), an older "Other systems" run (2) on the same
    commit, and the one `gh workflow run` starts (3), listed one poll late."""

    def __init__(self, last: str = "[]", new_conclusion: str = "success", main: str = CI_SHA):
        self.last, self.new_conclusion, self.main = last, new_conclusion, main
        self.started = False
        self.polls_after_start = 0
        self.viewed: list[int] = []

    def __call__(self, args: list[str]) -> str:
        if args[0] == "api":
            return self.main + "\n"
        if args[:2] == ["workflow", "run"]:
            assert args[2:] == ["other-systems.yml", "--ref", "main"]
            self.started = True
            return ""
        if args[:2] == ["run", "list"]:
            if "--status" in args:
                return self.last
            assert args[args.index("--commit") + 1] == CI_SHA
            if args[args.index("--event") + 1] == "push":
                return json.dumps([{"databaseId": 1}])
            assert args[args.index("--workflow") + 1] == "other-systems.yml"
            self.polls_after_start += self.started
            return json.dumps(
                [{"databaseId": i} for i in ([3, 2] if self.polls_after_start > 1 else [2])]
            )
        run_id = int(args[2])
        self.viewed.append(run_id)
        conclusion = {1: "success", 2: "failure", 3: self.new_conclusion}[run_id]
        jobs = [
            {"name": "rust / rust (macos-latest)", "conclusion": "success"},
            {"name": "daemon / daemon tests (windows-latest)", "conclusion": conclusion},
        ]
        return json.dumps(
            {"name": f"W{run_id}", "status": "completed", "conclusion": conclusion, "jobs": jobs}
        )


def _last(conclusion: str) -> str:
    return _nights(conclusion)


def _nights(*conclusions: str) -> str:
    """Nightly runs on one commit, newest first; the last one is run 2."""
    run = {"headSha": CI_SHA, "createdAt": "2026-12-24T02:17:09Z", "event": "schedule"}
    numbers = range(len(conclusions) + 1, 1, -1)
    return json.dumps(
        [
            {**run, "databaseId": i, "conclusion": c}
            for i, c in zip(numbers, conclusions, strict=True)
        ]
    )


@pytest.mark.parametrize(
    ("last", "line"),
    [
        (
            _last("failure"),
            "Other systems: failed at c2f56aa on 2026-12-24 (run 2): "
            "daemon / daemon tests (windows-latest)",
        ),
        (_last("success"), "Other systems: passed at c2f56aa on 2026-12-24 (run 2)"),
        ("[]", "Other systems: no finished run yet"),
        ("<html>", "Other systems: the last run could not be read (JSONDecodeError)"),
        (
            _nights("cancelled", "success", "success", "failure"),
            "Other systems: failed at c2f56aa on 2026-12-24 (run 2): "
            "daemon / daemon tests (windows-latest)",
        ),
        ('[{"databaseId": 2}]', "Other systems: the last run could not be read (KeyError)"),
    ],
)
def test_ci_wait_names_the_last_other_systems_run_without_failing(
    last: str, line: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_wait, "head_sha", lambda: CI_SHA)
    assert ci_wait.main([], gh=FakeOthers(last=last)) == 0
    assert capsys.readouterr().out.splitlines()[-1] == line


@pytest.mark.parametrize(("conclusion", "code"), [("success", 0), ("failure", 1)])
def test_ci_others_waits_for_the_run_it_started(
    conclusion: str, code: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_wait, "head_sha", lambda: CI_SHA)
    monkeypatch.setattr(ci_wait, "POLL_S", 0.0)
    gh = FakeOthers(new_conclusion=conclusion)
    assert ci_wait.main(["--others"], gh=gh) == code
    assert gh.viewed == [3]
    out = capsys.readouterr().out
    assert f"  daemon / daemon tests (windows-latest): {conclusion}" in out


def test_ci_others_refuses_when_head_is_not_the_pushed_main(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_wait, "head_sha", lambda: CI_SHA)
    gh = FakeOthers(main="5b81b1bdb34993e35d79f7263c4ff760861fe6a2")
    assert ci_wait.main(["--others"], gh=gh) == 2
    assert not gh.started
    assert "HEAD (c2f56aa) is not the pushed main (5b81b1b)" in capsys.readouterr().err


def test_ci_others_never_repeats_a_failed_workflow_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci_wait, "head_sha", lambda: CI_SHA)
    calls: list[list[str]] = []
    github = FakeOthers()

    def gh(args: list[str]) -> str:
        calls.append(args)
        if args[0] == "workflow":
            raise ci_wait.GhError("HTTP 500")
        return github(args)

    assert ci_wait.main(["--others"], gh=gh) == 2
    assert [args[0] for args in calls] == ["api", "run", "workflow"]
    assert capsys.readouterr().err == "ci-wait: gh failed: HTTP 500\n"


class FakeLast:
    """GitHub with ``runs`` as the finished push runs on main, newest first."""

    def __init__(self, *runs: tuple[int, str, str]):
        self.runs = [
            {"databaseId": i, "workflowName": name, "conclusion": conclusion}
            | {"headSha": f"{i}" * 40, "createdAt": "2026-12-25T09:44:49Z"}
            for i, name, conclusion in runs
        ]

    def __call__(self, args: list[str]) -> str:
        if args[:2] == ["run", "view"]:
            jobs = [("lint", "success"), ("daemon tests (ubuntu-latest)", "failure")]
            return json.dumps({"jobs": [{"name": n, "conclusion": c} for n, c in jobs]})
        assert args[:2] == ["run", "list"]
        assert args[args.index("--status") + 1] == "completed"
        if "--workflow" in args:
            return _last("success")
        assert args[args.index("--branch") + 1] == "main"
        assert args[args.index("--event") + 1] == "push"
        return json.dumps(self.runs)


OTHERS_LINE = "Other systems: passed at c2f56aa on 2026-12-24 (run 2)"


def test_ci_last_is_green_when_each_workflows_last_run_is(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runs = [(9, "Lint", "success"), (8, "Daemon", "success"), (7, "Daemon", "failure")]
    assert ci_wait.main(["--last"], gh=FakeLast(*runs)) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Lint: passed at 9999999 on 2026-12-25 (run 9)",
        "Daemon: passed at 8888888 on 2026-12-25 (run 8)",
        OTHERS_LINE,
    ]


def test_ci_last_is_red_behind_a_newer_push_that_skipped_or_cancelled_the_workflow(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runs = [(9, "Lint", "success"), (8, "Daemon", "cancelled"), (7, "Daemon", "failure")]
    assert ci_wait.main(["--last"], gh=FakeLast(*runs)) == 1
    assert capsys.readouterr().out.splitlines() == [
        "Lint: passed at 9999999 on 2026-12-25 (run 9)",
        "Daemon: failed at 7777777 on 2026-12-25 (run 7): daemon tests (ubuntu-latest)",
        OTHERS_LINE,
    ]


def test_ci_last_that_cant_be_read_is_2(capsys: pytest.CaptureFixture[str]) -> None:
    def down(args: list[str]) -> str:
        raise ci_wait.GhError("HTTP 502")

    for gh, error in [
        (down, "ci-wait: gh failed: HTTP 502"),
        (lambda args: "<html>", "ci-last: can't read gh's answer (JSONDecodeError)"),
        (FakeLast(), "ci-last: no finished push run on main"),
    ]:
        assert ci_wait.main(["--last"], gh=gh) == 2
        assert capsys.readouterr().err == error + "\n"


# Expected skips (tests/skips.py and expected_skips.toml) and the workflows that check them.

SKIPPING = """
import pytest

@pytest.mark.skip(reason="no pnpm")
def test_skips(): pass

def test_runs(): pass
"""


def _skip_run(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, listed: list[str], *args: str
) -> pytest.RunResult:
    """Run the files in ``pytester`` with ``listed`` as the tests expected to skip here."""
    skip_list = pytester.path / "expected_skips.toml"
    skip_list.write_text(
        "job = [\n"
        + "".join(
            f'{{ test = "{test}", platforms = ["{sys.platform}"], reason = "x" }},\n'
            for test in listed
        )
        + "]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(skips, "SKIP_LIST", skip_list)
    pytester.makeconftest(  # xdist's workers import tests.skips too
        f"import sys\nsys.path.append({str(TESTS_DIR.parent)!r})\n"
        'pytest_plugins = ["tests.skips"]\n'
    )
    return pytester.runpytest_inprocess("--expected-skips=job", *args)


def test_a_listed_skip_passes(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    pytester.makepyfile(test_x=SKIPPING)
    # A listed test may also run: an opt-in test on a machine that opts in.
    result = _skip_run(pytester, monkeypatch, ["test_x.py::test_skips", "test_x.py::test_runs"])
    assert result.ret == pytest.ExitCode.OK


def test_an_unlisted_skip_fails(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    pytester.makepyfile(test_x=SKIPPING)
    result = _skip_run(pytester, monkeypatch, [])
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["unexpected skip: test_x.py::test_skips (*no pnpm)"])


def test_a_listed_test_that_neither_skips_nor_runs_fails(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytester.makepyfile(test_x=SKIPPING)
    listed = ["test_x.py::test_skips", "test_x.py::test_renamed"]
    result = _skip_run(pytester, monkeypatch, listed)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["listed, but neither skipped nor ran: test_x.py::test_renamed"])


@pytest.mark.integration
def test_an_unlisted_module_skip_fails_under_xdist(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytester.makepyfile(
        test_x=SKIPPING, test_y='import pytest\npytest.skip("gone", allow_module_level=True)\n'
    )
    result = _skip_run(pytester, monkeypatch, ["test_x.py::test_skips"], "-n", "2")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["unexpected skip: test_y.py (*gone)"])
    result.stdout.no_fnmatch_line("*test_x.py::test_skips*")


def test_a_skip_listed_for_another_platform_is_not_expected_here() -> None:
    windows = "tests/core/test_auth.py::test_loose_token_file_mode_is_tightened"
    assert windows in skips.expected_skips("daemon", "win32")
    assert windows not in skips.expected_skips("daemon", "linux")


def test_every_expected_skip_has_platforms_and_a_reason() -> None:
    entries = tomllib.loads(skips.SKIP_LIST.read_text(encoding="utf-8"))["daemon"]
    for entry in entries:
        assert entry["reason"].strip(), entry
        assert entry["platforms"], entry
        assert set(entry["platforms"]) <= {"linux", "darwin", "win32"}, entry
    assert len({entry["test"] for entry in entries}) == len(entries)


def _workflow(name: str) -> dict[str, Any]:
    path = TESTS_DIR.parents[1] / ".github" / "workflows" / name
    data: dict[str, Any] = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    return data


def _commands(workflow: dict[str, Any], job: str) -> list[str]:
    return [step.get("run", "") for step in workflow["jobs"][job]["steps"]]


def test_the_template_workflow_runs_every_template_test_on_template_changes() -> None:
    workflow = _workflow("template.yml")
    for event in ("push", "pull_request"):
        assert {
            "templates/**",
            "daemon/src/spoolhq/templates/**",
            "daemon/src/spoolhq/services/templates/**",
            "daemon/tests/templates/**",
            ".github/workflows/template.yml",
        } <= set(workflow["on"][event]["paths"])
    command = "uv run --directory daemon pytest -q --expected-skips=template tests/templates"
    assert command in _commands(workflow, "template")


def test_the_daemon_workflow_checks_its_skips() -> None:
    (command,) = [
        run for run in _commands(_workflow("daemon.yml"), "daemon") if "just test-daemon" in run
    ]
    assert "--expected-skips=daemon" in command


# Linux on every push, macOS and Windows at night (DECISIONS 751).

MATRIX_WORKFLOWS = {"daemon.yml", "rust.yml", "package.yml", "template.yml"}
LINUX, MACOS, WINDOWS = "ubuntu-latest", "macos-latest", "windows-latest"


def _systems(expression: str, event: str, ref_type: str) -> list[str]:
    """Evaluate a matrix line: `fromJSON(a && b && 'list' || … || 'list')`, no brackets."""
    match = re.fullmatch(r"\$\{\{ fromJSON\( ?(.+)\) \}\}", expression)
    assert match, expression
    context = {"github.event_name": event, "github.ref_type": ref_type}
    for alternative in match[1].split(" || "):
        *conditions, value = alternative.split(" && ")
        pairs = [condition.split(" == ") for condition in conditions]
        if all(context[name] == wanted.strip("'") for name, wanted in pairs):
            systems: list[str] = json.loads(value.strip("'"))
            return systems
    raise AssertionError(f"no alternative holds: {expression}")


@pytest.mark.parametrize("name", sorted(MATRIX_WORKFLOWS))
@pytest.mark.parametrize(
    ("event", "ref_type", "systems"),
    [
        ("push", "branch", [LINUX]),
        ("push", "tag", [LINUX, MACOS, WINDOWS]),
        ("pull_request", "branch", [LINUX, MACOS, WINDOWS]),
        ("schedule", "branch", [MACOS, WINDOWS]),
        ("workflow_dispatch", "branch", [MACOS, WINDOWS]),
    ],
)
def test_the_event_chooses_the_systems(
    name: str, event: str, ref_type: str, systems: list[str]
) -> None:
    workflow = _workflow(name)
    assert {"push", "pull_request", "workflow_call"} <= set(workflow["on"])
    (job,) = workflow["jobs"].values()
    assert job["runs-on"] == "${{ matrix.os }}"
    assert _systems(job["strategy"]["matrix"]["os"], event, ref_type) == systems


def test_no_test_id_is_too_long_for_windows(request: pytest.FixtureRequest) -> None:
    """pytest puts the id in an environment variable: at most 32,767 characters there."""
    ids = {item.nodeid for item in request.session.items}
    assert [name[:100] for name in ids if len(name) > 32_000] == []


def test_no_two_workflows_share_a_concurrency_group() -> None:
    groups: dict[str, str] = {}
    for path in (REPO / ".github" / "workflows").glob("*.yml"):
        workflow = _workflow(path.name)
        group = workflow["concurrency"]["group"]
        if path.name in MATRIX_WORKFLOWS:
            # In a called workflow it is the caller's name, the same for all four.
            assert "github.workflow" not in group, path.name
            assert "${{ github.event_name }}" in group, path.name
        groups[path.name] = group.replace("${{ github.workflow }}", workflow["name"])
    assert groups.keys() >= MATRIX_WORKFLOWS | {"other-systems.yml"}
    assert len(set(groups.values())) == len(groups), groups


def test_other_systems_calls_the_four_workflows_without_secrets() -> None:
    workflow = _workflow("other-systems.yml")
    assert set(workflow["on"]) == {"schedule", "workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read"}
    calls = {name: job for name, job in workflow["jobs"].items() if "uses" in job}
    [compare] = workflow["jobs"]["changed"]["steps"]
    assert "--status completed" in compare["run"]  # a red commit isn't tested again at night
    assert 'if [ "$EVENT" = schedule ]' in compare["run"]  # by hand everything runs
    assert set(workflow["jobs"]) - set(calls) == {"changed"}
    called = sorted(job["uses"] for job in calls.values())
    assert called == sorted(f"./.github/workflows/{name}" for name in MATRIX_WORKFLOWS)
    for job in calls.values():
        assert job["if"] == "needs.changed.outputs.run == 'true'"
        assert job["needs"] == "changed"  # side by side: none waits for another
        assert "secrets" not in job
    text = (REPO / ".github" / "workflows" / "other-systems.yml").read_text(encoding="utf-8")
    assert "secrets." not in text


# The Graphify program (tools/graphify/build.py and graphify.yml, T162).

graphify_build = _script("build", REPO / "tools" / "graphify")


def _package(folder: Path, name: str, files: dict[str, str]) -> Distribution:
    info = folder / f"{name}-1.0.dist-info"
    (info / "licenses").mkdir(parents=True)
    (info / "METADATA").write_text(f"Name: {name}\nVersion: 1.0\n", encoding="utf-8", newline="\n")
    for path, text in files.items():
        (info / path).write_text(text, encoding="utf-8", newline="\n")
    record = "".join(f"{info.name}/{path},,\n" for path in ("METADATA", *files))
    (info / "RECORD").write_text(record, encoding="utf-8", newline="\n")
    return Distribution.at(info)


def test_a_package_without_a_licence_text_fails_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(graphify_build, "OWN_TEXTS", tmp_path / "own")
    (tmp_path / "own").mkdir()
    good = _package(tmp_path, "good", {"licenses/LICENSE": "MIT", "licenses/NOTICE": "by us"})
    bare = _package(tmp_path, "bare", {})
    assert graphify_build.licences([good])["good 1.0"] == "MIT\n\nby us"
    with pytest.raises(SystemExit, match="bare-1.0 has no licence text"):
        graphify_build.licences([good, bare])
    (tmp_path / "own" / "bare-1.0.txt").write_text("ISC", encoding="utf-8", newline="\n")
    assert graphify_build.licences([bare])["bare 1.0"] == "ISC"


def test_the_release_has_the_sums_and_each_text_with_its_systems(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="no program was built"):
        graphify_build.release(tmp_path)
    for target, text in {"linux": "MIT", "windows": "MIT and zlib"}.items():
        (tmp_path / f"graphify-{target}").write_bytes(target.encode())
        texts = json.dumps({"numpy 2": text, "Python 3": "PSF"})
        (tmp_path / f"licences-{target}.json").write_text(texts, encoding="utf-8", newline="\n")
    graphify_build.release(tmp_path)
    names = {"graphify-linux", "graphify-windows", "LICENSES.txt", "SHA256SUMS"}
    assert {path.name for path in tmp_path.iterdir()} == names
    sums = (tmp_path / "SHA256SUMS").read_text(encoding="utf-8")
    assert f"{hashlib.sha256(b'linux').hexdigest()}  graphify-linux\n" in sums
    text = (tmp_path / "LICENSES.txt").read_text(encoding="utf-8")
    assert text.count("PSF") == 1 and "numpy 2 (linux)" in text and "numpy 2 (windows)" in text


def test_only_the_last_job_of_the_graphify_workflow_can_write() -> None:
    workflow = _workflow("graphify.yml")
    assert set(workflow["on"]) == {"workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert [name for name, job in jobs.items() if "permissions" in job] == ["publish"]
    built = {(row["os"], row["target"]) for row in jobs["build"]["strategy"]["matrix"]["include"]}
    release = _workflow("release.yml")["jobs"]["build"]["strategy"]["matrix"]["include"]
    assert built == {(row["os"], row["target"]) for row in release}
    commands = _commands(workflow, "publish")
    # The updater reads GitHub's latest release, and a published file is never replaced.
    assert "--prerelease --latest=false" in commands[-1]
    assert commands[-2] == _commands(workflow, "check")[0] and "exit 1" in commands[-2]
    text = (REPO / ".github" / "workflows" / "graphify.yml").read_text(encoding="utf-8")
    assert "secrets." not in text
    assert re.findall(r"uses: (?!\S+@[0-9a-f]{40} # v)", text) == []
