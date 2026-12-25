"""A spec as the files that approval commits, and back."""

import re

import pytest

from spoolhq.services.uispec import (
    SPEC_FILE,
    UiSpec,
    is_ours,
    join_spec,
    parse_ui_spec,
    split_spec,
)
from tests.conftest import FIXTURES_DIR, UI_SPEC

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
FENCED = EXAMPLE.replace(
    "Button, Field", "```\n## Screens\n- [x](screens/x.md)\n## Tokens\n```\n\nButton, Field"
)
COMPARE = "docs/ui/screens/compare.md"
BUILT = EXAMPLE.replace(
    """status: existing
source: frontend/src/pages/compare/ui/ComparePage.tsx
reference: none
""",
    "status: new\nfrom: revisions\nreference: none\n\nTwo tables.\n\nThey scroll together.\n",
)


def parsed(text: str) -> UiSpec:
    result = parse_ui_spec(text)
    assert result.spec is not None, result.problems
    return result.spec


def texts(spec: UiSpec) -> list[tuple[str, str]]:
    return [*((s.name, s.text) for s in spec.shared), *((s.id, s.text) for s in spec.screens)]


@pytest.mark.parametrize(
    "text",
    [EXAMPLE, EXAMPLE.replace("\n", "\r\n"), FENCED, UI_SPEC, EXAMPLE.rstrip("\n")],
    ids=["example", "crlf", "fence", "one screen", "no last newline"],
)
def test_every_section_keeps_its_text(text: str) -> None:
    spec = parsed(text)
    files = split_spec(spec, {})
    assert all(is_ours(content) for content in files.values())
    joined = parse_ui_spec(join_spec(files))
    assert joined.spec is not None and texts(joined.spec) == texts(spec)
    assert split_spec(joined.spec, files) == files


def test_the_files() -> None:
    files = split_spec(parsed(EXAMPLE), {})
    assert list(files) == [SPEC_FILE, *(f"docs/ui/screens/{i}.md" for i in IDS)]
    assert files[SPEC_FILE].split("\n", 1)[0] == (
        "<!-- SpoolHQ writes this file. To change it, generate and approve a new plan. -->"
    )
    assert files[SPEC_FILE].endswith(
        "## Screens\n\n"
        "- [revisions](screens/revisions.md): `/revisions`, changed\n"
        "- [compare](screens/compare.md): `/compare`, existing\n"
        "- [demands](screens/demands.md): `/demands`, new\n"
    )
    assert not is_ours("# Our UI\n") and not is_ours("")


IDS = ("revisions", "compare", "demands")


def test_a_finished_screen_keeps_its_description() -> None:
    first = split_spec(parsed(BUILT), {})
    kept = split_spec(parsed(EXAMPLE), first)
    head = EXAMPLE[EXAMPLE.index("## Screen: compare") : EXAMPLE.index("\n## Screen: demands")]
    assert kept[COMPARE].endswith(f"-->\n\n{head}\nTwo tables.\n\nThey scroll together.\n\n")
    assert "status: new" not in kept[COMPARE]
    assert split_spec(parsed(EXAMPLE), kept) == kept
    assert not [p for p in parse_ui_spec(join_spec(kept)).problems if p.level == "error"]


def test_a_new_text_never_replaces_the_committed_description() -> None:
    first = split_spec(parsed(BUILT), {})
    three = "\nThree tables.\nSide by side.\nNo scrolling.\n"
    new = re.sub(r"(ComparePage\.tsx\nreference: none\n)", rf"\1{three}", EXAMPLE)
    files = split_spec(parsed(new), first)
    assert "They scroll together." in files[COMPARE] and "Three tables." not in files[COMPARE]
    assert "status: existing" in files[COMPARE]
    assert "Three tables.\nSide by side." in split_spec(parsed(new), {})[COMPARE]
