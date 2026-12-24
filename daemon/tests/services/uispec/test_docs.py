"""``docs/ui-spec.md`` says what the code does."""

import re

from spoolhq.services.uispec import CODES, MAX_SCREEN_CHARS, MAX_SCREENS, MAX_SHARED_CHARS
from tests.conftest import FIXTURES_DIR, TESTS_DIR

DOCS = (TESTS_DIR.parents[1] / "docs" / "ui-spec.md").read_text("utf-8")


def test_the_docs_list_every_problem_code_with_its_level() -> None:
    assert re.findall(r"^\| `([a-z-]+)` \| (error|note) \|", DOCS, re.M) == list(CODES.items())


def test_the_docs_example_is_the_fixture() -> None:
    example = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
    assert f"```markdown\n{example}```\n" in DOCS


def test_the_docs_give_the_limits() -> None:
    assert f"(or `No UI`): {MAX_SHARED_CHARS:,}\n" in DOCS
    assert f"- Each screen: {MAX_SCREEN_CHARS:,}\n- Screens: {MAX_SCREENS}\n" in DOCS
