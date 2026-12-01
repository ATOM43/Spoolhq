"""Path globs matched part by part: ``*`` stays in one folder, ``**`` spans folders."""

import pytest

from spoolhq.core.globs import glob_matches


@pytest.mark.parametrize(
    ("glob", "path", "expected"),
    [
        ("backend/tests/test_items*.py", "backend/tests/test_items.py", True),
        ("backend/tests/test_items*.py", "backend/tests/test_items_api.py", True),
        ("backend/tests/test_items*.py", "backend/tests/test_items/x.py", False),
        ("backend/tests/test_items*.py", "backend/tests/test_users.py", False),
        ("backend/tests/items/**", "backend/tests/items/a/b/test_x.py", True),
        ("backend/tests/items/**", "backend/tests/other/test_x.py", False),
        ("backend/**/test_x.py", "backend/test_x.py", True),
        ("backend/**/test_x.py", "backend/a/b/test_x.py", True),
        ("Backend/tests/x.py", "backend/tests/x.py", False),
    ],
)
def test_globs_match_part_by_part(glob: str, path: str, expected: bool) -> None:
    assert glob_matches(glob, path) is expected


def test_many_double_stars_stay_fast() -> None:
    glob = "a/" + "/".join(["**"] * 40) + "/nope"
    assert not glob_matches(glob, "a/" + "/".join(["b"] * 40) + "/x")
