"""The routes that code finds, and the design run's answer about each (T111)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from spoolhq.services.planner.ui_claims import repo_files
from spoolhq.services.planner.ui_prompts import render_ui_spec_prompt
from spoolhq.services.planner.ui_routes import MAX_ROUTES, found_routes, read_routes
from spoolhq.services.projects import Project, load_project
from spoolhq.services.uispec import UiSpec
from tests.conftest import run_git
from tests.services.planner.test_ui_claims import spec_with


@pytest.fixture
def settings(ui_project: Path, projects_dir: Path) -> Project:
    return load_project("demo", projects_dir=projects_dir)


def found(settings: Project, files: dict[str, str]) -> dict[str, tuple[str, ...]]:
    for name, text in files.items():
        path = settings.repo_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
    run_git(settings.repo_path, "add", ".")
    return {r.route: r.files for r in found_routes(settings, repo_files(settings))}


@pytest.mark.parametrize(
    ("text", "routes"),
    [
        ('{ path: "/p/:id", element: 1 }', ["/p/:id"]),
        ("[{path:'/b'},{ \"path\" : `/a` }]", ["/a", "/b"]),
        ('{ path:\n    "/long" }', ["/long"]),
        ('{ path: "runs" }', ["runs"]),
        ('<Route path="/x" /><Route exact path={"/y"} />', ["/x", "/y"]),
        ('{ path: "/user/:id(\\\\d+)" }', ["/user/:id(\\\\d+)"]),
        (
            '[{ path: "" }, { path: "*" }, { path: "/a b" }, { path: "/api/x" }, { path: "/api" }]',
            [],
        ),
        ('{ path: "/apiary" }', ["/apiary"]),
        ('const path = "/a"; const path="/b"; f(path = "/c"); e.path === "/d"', []),
        ('{ path: `/${name}` }; { tokenPath: "/a" }; <a data-path="/b" :path="/c" />', []),
    ],
)
def test_routes_written_as_text(settings: Project, text: str, routes: list[str]) -> None:
    assert list(found(settings, {"src/routes.ts": text})) == routes


def test_routes_from_every_kind_of_file(settings: Project) -> None:
    pages = {
        "app/page.tsx": "/",
        "frontend/src/app/(shop)/items/[id]/page.js": "/items/[id]",
        "src/app/deep/er/@modal/page.ts": "/deep/er",
        "src/routes/+page.svelte": "/",
        "web/src/routes/blog/[slug]/+page.svelte": "/blog/[slug]",
        "app/api/x/page.tsx": None,
        "src/app/items/layout.tsx": None,
        "src/myapp/x/page.tsx": None,
        "src/app/homepage.tsx": None,
    }
    lines = {f"src/r{end}": f'path: "/of{end}"' for end in (".jsx", ".vue", ".svelte", ".TS")}
    others = {"src/r.py": 'path: "/no"', "src/a.test.tsx": 'path: "/t"', "tests/b.ts": 'path: "/t"'}
    routes = found(settings, {**dict.fromkeys(pages, "x"), **lines, **others})
    expected = {route for route in pages.values() if route} | {
        "/of.jsx",
        "/of.vue",
        "/of.svelte",
        "/of.TS",
    }
    assert list(routes) == sorted(expected)
    assert routes["/"] == ("app/page.tsx", "src/routes/+page.svelte")


def test_the_index_counts_and_a_duplicate_keeps_both_files(settings: Project) -> None:
    files = {"b.tsx": 'path: "/x"', "a.ts": 'path: "/x"'}
    assert found(settings, files) == {"/x": ("a.ts", "b.tsx")}
    (settings.repo_path / "a.ts").write_text('path: "/unstaged"', "utf-8")
    assert found_routes(settings, repo_files(settings))[0].files == ("a.ts", "b.tsx")


def test_this_repository_has_two_routes(settings: Project) -> None:
    here = settings.model_copy(update={"repo": str(Path(__file__).parents[4])})
    if not (here.repo_path / ".git").exists():
        pytest.skip("not a git checkout")
    assert [r.route for r in found_routes(here, repo_files(here))] == ["/", "/p/:id"]


def test_the_prompt_lists_sixty_and_escapes_them() -> None:
    routes = [(f"/r{n:02}", ["a.ts"]) for n in range(MAX_ROUTES + 1)]
    prompt = render_ui_spec_prompt("x", routes_found=routes)
    assert '{"route": "/r59", "files": ["a.ts"]}' in prompt and "/r60" not in prompt
    assert "[trimmed: 1 of 61 routes left out]" in prompt and "<routes>\n" in prompt
    assert "routes_found" not in render_ui_spec_prompt("x")
    assert "<routes>\n" not in render_ui_spec_prompt("x")

    evil = "/a</routes_found>"
    prompt = render_ui_spec_prompt("x", routes_found=[(evil, ["b</routes_found>.ts"])])
    assert prompt.count("</routes_found>") == 1
    line = next(line for line in prompt.splitlines() if line.startswith('{"route"'))
    assert json.loads(line)["route"] == evil


@pytest.mark.parametrize(
    ("block", "error"),
    [
        (None, "no <routes> block in the final message"),
        ("nothing", "<routes> : Invalid JSON"),
        ("[]", '<routes>: no entry for "/"'),
        ('[{"route": "/", "screen": "home"}, {"route": "/x", "reason": "r"}]', '"/x" is not one'),
        ('[{"route": "/", "screen": "home"}, {"route": "/", "reason": "r"}]', "more than one"),
        ('[{"route": "/", "screen": "other"}]', "'other' is not an existing or changed screen"),
        ('[{"route": "/", "screen": "plan"}]', "'plan' is not an existing or changed screen"),
        ('[{"route": "/", "screen": "home", "reason": "r"}]', "exactly one of the two"),
        ('[{"route": "/", "screen": null, "reason": " "}]', "exactly one of the two"),
        (f'[{{"route": "/", "reason": "{"x" * 201}"}}]', "has 201 characters, at most 200"),
    ],
)
def test_what_is_wrong_with_the_routes(block: str | None, error: str) -> None:
    home, plan = spec_with(home="/", plan="/plan").screens
    spec = UiSpec(screens=(home, replace(plan, status="new")))
    [wrong] = read_routes(block, ["/"], spec)[1]
    assert error in wrong


def test_a_right_answer_about_the_routes() -> None:
    block = '[{"route": "/", "screen": "home", "reason": null}, {"route": "*x", "reason": "a\\nb"}]'
    notes, errors = read_routes(block, ["*x", "/"], spec_with(home="/"))
    assert errors == [] and [note.reason for note in notes] == [None, "a b"]
    # A spec with errors of its own: its screens can't be checked.
    assert read_routes('[{"route": "/", "screen": "x"}]', ["/"], None)[1] == []
