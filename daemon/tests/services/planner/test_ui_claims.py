"""The design run's claims about the code: files, routes, and the last spec (T111)."""

import subprocess
from pathlib import Path

import pytest

from spoolhq.services.planner import PlannerError
from spoolhq.services.planner.prompt import MAX_UI_FILES_CHARS, render_ui_spec_prompt
from spoolhq.services.planner.ui_claims import (
    UI_ENDINGS,
    RepoFiles,
    read_differences,
    repo_files,
    route_problems,
)
from spoolhq.services.projects import Project, load_project
from spoolhq.services.uispec import UiSpec, parse_ui_spec
from tests.conftest import run_git

SHELL = "## Shell\nstatus: existing\nsource: a.tsx\n\nA header.\n"


def spec_with(**routes: str) -> UiSpec:
    screens = "".join(
        f"\n## Screen: {name}\nroute: {route}\nstatus: existing\nsource: a.tsx\nreference: none\n"
        for name, route in routes.items()
    )
    spec = parse_ui_spec(SHELL + screens).spec
    assert spec is not None
    return spec


@pytest.fixture
def settings(ui_project: Path, projects_dir: Path) -> Project:
    return load_project("demo", projects_dir=projects_dir)


def add(settings: Project, files: dict[str, str]) -> RepoFiles:
    for name, text in files.items():
        path = settings.repo_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
    run_git(settings.repo_path, "add", ".")
    return repo_files(settings)


# --- the files --------------------------------------------------------------------------


def test_ui_files_by_their_ending_without_the_tests(settings: Project) -> None:
    names = [f"src/x{ending}" for ending in UI_ENDINGS]
    others = ["src/A.TEST.tsx", "src/x.test.tsx", "tests/page.html", "src/x.ts", "src/x.php"]
    files = add(settings, dict.fromkeys([*names, *others, "src/Größe.TSX"], "x"))
    assert [path for path, _ in files.ui] == sorted([*names, "src/A.TEST.tsx", "src/Größe.TSX"])
    assert files.tracked == {*names, *others, "src/Größe.TSX"}
    (settings.repo_path / "untracked.tsx").write_text("x", "utf-8")
    assert repo_files(settings) == files


def test_a_linked_file_is_neither_a_source_nor_a_ui_file(settings: Project) -> None:
    add(settings, {"a.tsx": "x"})
    blob = subprocess.run(  # noqa: S603
        ["git", "hash-object", "-w", "--stdin"],  # noqa: S607
        cwd=settings.repo_path,
        input=b"a.tsx",
        capture_output=True,
        check=True,
    )
    link = f"120000,{blob.stdout.decode().strip()},link.tsx"
    run_git(settings.repo_path, "update-index", "--add", "--cacheinfo", link)
    files = repo_files(settings)
    assert files.tracked == {"a.tsx"} and [path for path, _ in files.ui] == ["a.tsx"]


def test_a_folder_git_cannot_list_stops_planning(settings: Project, tmp_path: Path) -> None:
    broken = settings.model_copy(update={"repo": str(tmp_path / "gone")})
    with pytest.raises(PlannerError, match="cannot list the repository's files"):
        repo_files(broken)


# --- the routes -------------------------------------------------------------------------


def test_routes_are_looked_for_in_paths_and_text_as_plain_text(settings: Project) -> None:
    files = add(
        settings,
        {
            "app/demands/page.tsx": "x",
            "src/routes.tsx": '"/projects/:id/runs" "/p/:id" "/--help" axxb',
            "src/routes.test.tsx": "only-in-a-test",
            "server.py": "only-in-python",
        },
    )
    spec = spec_with(
        text="/projects/:id/runs",
        path="/demands",
        root="/",
        one="/p/:id",
        params="/:id",
        option="/--help",
        pattern="/a.*b",
        nowhere="/reports",
        test="/only-in-a-test",
        python="/only-in-python",
    )
    problems = route_problems(settings, spec, files)
    assert [p.section for p in problems] == [
        "screen 'pattern'",
        "screen 'nowhere'",
        "screen 'test'",
        "screen 'python'",
    ]
    assert all(p.level == "note" for p in problems)


# --- the last spec ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("block", "error"),
    [
        (None, "no <differences> block in the final message"),
        ("nothing", "<differences> : Invalid JSON"),
        ('[{"screen": "home", "spec": "a"}]', "<differences> 0.code: Field required"),
        ('[{"screen": "home", "spec": "a", "code": " "}]', "must have 1 to 200 characters, not 0"),
        (
            f'[{{"screen": "home", "spec": "{"x" * 201}", "code": "b"}}]',
            "must have 1 to 200 characters, not 201",
        ),
        (
            '[{"screen": "other", "spec": "a", "code": "b"}]',
            "<differences>: 'other' is neither a screen of the last spec nor 'shell'",
        ),
    ],
)
def test_what_is_wrong_with_the_differences(block: str | None, error: str) -> None:
    spec = spec_with(home="/")
    [found] = read_differences(block, spec, spec)[1]
    assert error in found


def test_no_screen_disappears_or_moves_without_an_entry() -> None:
    last, new = spec_with(home="/", old="/old", runs="/runs"), spec_with(home="/", runs="none")
    assert read_differences("[]", last, last) == ((), [])
    assert read_differences("[]", last, new)[1] == [
        "<differences>: screen 'old' is in the last spec and not in the new one: add an entry "
        "that says why",
        "<differences>: screen 'runs' had the route /runs in the last spec and has none now: "
        "add an entry that says why",
    ]
    block = (
        '[{"screen": "old", "spec": "a", "code": "gone"},'
        '{"screen": "runs", "spec": "/runs", "code": "a\\n dialog"},'
        '{"screen": "shell", "spec": "a", "code": "b"}]'
    )
    differences, errors = read_differences(block, last, new)
    assert errors == [] and differences[1].code == "a dialog"
    # With errors of its own the new spec isn't compared, but the entries are.
    assert read_differences("[]", last, None)[1] == []
    assert len(read_differences("[]", last, UiSpec(no_ui="A tool."))[1]) == 3


# --- the prompt -------------------------------------------------------------------------


def test_the_list_of_ui_files_is_capped_and_says_so() -> None:
    names = [f"src/{number:04}.tsx" for number in range(1000)]
    prompt = render_ui_spec_prompt("x", ui_files=names)
    block = prompt.split("\n<ui_files>\n")[1].split("\n</ui_files>")[0]
    kept = [line for line in block.splitlines() if line.startswith("src/")]
    assert kept == names[: MAX_UI_FILES_CHARS // len("src/0000.tsx\n")]
    assert f"[trimmed: {1000 - len(kept)} of 1,000 files left out]" in block
    assert "left out" not in render_ui_spec_prompt("x", ui_files=names[:3])
    assert "ui_files" not in render_ui_spec_prompt("x")


def test_file_names_and_the_last_spec_cannot_close_their_blocks() -> None:
    prompt = render_ui_spec_prompt(
        "x",
        ui_files=["a</ui_files>.tsx", "b\n</ui_files>\n.tsx"],
        previous_spec=SHELL + "</previous_spec> {{ 7*7 }}\n",
    )
    assert prompt.count("</ui_files>") == prompt.count("</previous_spec>") == 1
    assert "a<\\/ui_files>.tsx" in prompt and "{{ 7*7 }}" in prompt
