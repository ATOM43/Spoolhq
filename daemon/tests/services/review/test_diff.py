import re

from spoolhq.services.review import DIFF_MAX_CHARS, trim_diff


def file_diff(name: str, lines: int) -> str:
    header = (
        f"diff --git a/{name} b/{name}\nindex 0000000..1111111 100644\n--- a/{name}\n+++ b/{name}\n"
    )
    hunk = f"@@ -1,0 +1,{lines} @@\n" + "".join(f"+line {i} of {name}\n" for i in range(lines))
    return header + hunk


def test_small_diff_is_unchanged() -> None:
    diff = file_diff("a.py", 3)
    assert trim_diff(diff) == (diff, False)


def test_a_diff_of_399_000_characters_is_unchanged() -> None:
    diff = file_diff("tests/test_a.py", 1)
    diff += "+" + "x" * (399_000 - len(diff) - 2) + "\n"
    assert len(diff) == 399_000
    assert trim_diff(diff, ["**/tests/**"]) == (diff, False)


def test_a_long_diff_shows_the_tests_last() -> None:
    tests = ["a/tests/test_one.py", "a/tests/test_two.py"]
    code = ["b/one.py", "b/two.py"]
    chunks = {name: file_diff(name, 100) for name in (*tests, *code)}
    limit = sum(len(chunks[name]) for name in (*code, tests[0])) + 600
    text, trimmed = trim_diff("".join(chunks.values()), ["**/tests/**"], limit)
    assert trimmed and len(text) <= limit
    assert [name for name in chunks if chunks[name] in text] == [tests[0], *code]
    order = [text.index(f"diff --git a/{name} ") for name in (*code, *tests)]
    assert order == sorted(order)  # each group in the order of the diff
    assert "Changed files (4):\n" + "".join(f"- {name}\n" for name in chunks) in text


def test_large_diff_keeps_every_header_and_whole_files() -> None:
    names = [f"src/module_{i:02}.py" for i in range(12)]
    files = [file_diff(name, 1700) for name in names]
    diff = "".join(files)
    assert len(diff) > DIFF_MAX_CHARS

    text, trimmed = trim_diff(diff)

    assert trimmed
    assert len(text) <= DIFF_MAX_CHARS
    for name in names:
        assert f"diff --git a/{name} b/{name}\n" in text
        assert f"- {name}\n" in text  # the list of changed files
    shown = [name for name, chunk in zip(names, files, strict=True) if chunk in text]
    assert shown == names[: len(shown)]  # whole files, in diff order
    assert 0 < len(shown) < 12
    note = f"[diff trimmed: {len(shown)} of 12 files shown in full; read the others with the Read"
    assert note in text
    assert re.search(r"Changed files \(12\):", text)


def test_headers_alone_over_the_limit_still_fit() -> None:
    diff = "".join(file_diff(f"f{i}.py", 1) for i in range(50))
    text, trimmed = trim_diff(diff, limit=2_000)
    assert trimmed
    assert len(text) <= 2_000
    assert text.endswith("read the others with the Read tool]\n")
