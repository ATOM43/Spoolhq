"""The tests of a Rust source file, read from its text; nothing is compiled or run.

A test is a function with ``#[test]`` or an attribute whose path ends in ``::test``
(``#[tokio::test]``). Comments, strings and characters are blanked out first, so what they
hold never counts. Everything here takes one pass over the text, whatever is in it.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass

_TOKEN = re.compile(
    r"""(?P<line>//[^\n]*)
    |(?P<block>/\*)
    |\b(?:r|br|cr)(?P<hashes>\#*)"
    |(?P<string>"(?:[^"\\]|\\.)*+(?:"|\Z))
    |(?P<char>'(?:\\(?:u\{[0-9a-fA-F_]{1,8}\}|x[0-9a-fA-F]{2}|.)|[^\\'\n])')""",
    re.VERBOSE | re.DOTALL,
)
_COMMENT_EDGE = re.compile(r"/\*|\*/")
_NOT_NEWLINE = re.compile(r"[^\n]+")
_ATTRIBUTE = re.compile(r"\s*#\s*\[")
_BRACKET = re.compile(r"[\[\]]")
_PATH = re.compile(r"\s*(?:::\s*)?(\w+(?:\s*::\s*\w+)*)")
_FUNCTION = re.compile(
    r"\s*(?:(?:pub(?:\s*\([^()]{0,200}\))?|default|const|async|unsafe|extern)\s+)*"
    r"fn\s+(?:r\#)?(\w+)"
)


@dataclass(frozen=True)
class RustTest:
    name: str
    line: int
    ignored_at: int | None
    """The line of its ``#[ignore]``, or of a ``cfg_attr`` that adds one."""


def _comment_end(text: str, start: int) -> int:
    """After the block comment that opens at ``start``; they nest."""
    depth = 0
    for edge in _COMMENT_EDGE.finditer(text, start):
        depth += 1 if edge.group() == "/*" else -1
        if depth == 0:
            return edge.end()
    return len(text)


def _code(text: str) -> str:
    """``text`` with comments, strings and characters as blanks, line breaks kept."""
    parts: list[str] = []
    at = 0
    while (token := _TOKEN.search(text, at)) is not None:
        end = token.end()
        if token["block"]:
            end = _comment_end(text, token.start())
        elif token["hashes"] is not None:
            close = '"' + token["hashes"]
            found = text.find(close, end)
            end = len(text) if found < 0 else found + len(close)
        blank = _NOT_NEWLINE.sub(lambda m: " " * len(m.group()), text[token.start() : end])
        parts += [text[at : token.start()], blank]
        at = end
    return "".join([*parts, text[at:]])


def _attribute_end(code: str, start: int) -> int:
    """After the ``]`` that closes an attribute whose content starts at ``start``."""
    depth = 1
    for bracket in _BRACKET.finditer(code, start):
        depth += 1 if bracket.group() == "[" else -1
        if depth == 0:
            return bracket.end()
    return len(code)


def rust_tests(text: str) -> list[RustTest]:
    code = _code(text)
    breaks = [m.start() for m in re.finditer("\n", code)]

    def line_of(at: int) -> int:
        return bisect_right(breaks, at) + 1

    tests: list[RustTest] = []
    at = 0
    while (hash_at := code.find("#", at)) >= 0:
        is_test, ignored_at = False, None
        at = hash_at
        # The attributes of one item, which may stand on lines of their own.
        while (opening := _ATTRIBUTE.match(code, at)) is not None:
            at = _attribute_end(code, opening.end())
            content = code[opening.end() : max(opening.end(), at - 1)]
            path = _PATH.match(content)
            last = re.split(r"\s*::\s*", path[1])[-1] if path else ""
            is_test = is_test or last == "test"
            if last == "ignore" or (last == "cfg_attr" and re.search(r"\bignore\b", content)):
                ignored_at = line_of(opening.end())
        if at == hash_at:
            at += 1
        elif is_test and (function := _FUNCTION.match(code, at)) is not None:
            tests.append(RustTest(function[1], line_of(function.start(1)), ignored_at))
    return tests
