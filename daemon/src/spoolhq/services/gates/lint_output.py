"""Which files a linter's output names, one entry per problem (pure)."""

import re

LINE_CHARS = 2_000
_ARROW = re.compile(r"\s+--> (.+?):\d+:\d+")  # ruff, rustc: "  --> app/x.py:44:101"
# mypy, gcc, ruff concise, golangci: "x.py:3:1: E501 …"; tsc: "x.ts(3,1): error …"; pyright,
# tsc pretty: "x.ts:3:1 - error …"; biome: "x.ts:3:1 lint/…". A note belongs to the line above.
_PLAIN = re.compile(
    r"\s*((?:[A-Za-z]:[\\/])?[^\s:(][^:(]*)(?::\d+(?::\d+)?|\(\d+,\d+\))(?::| -|(?= ))\s*"
    r"(?!note\b)\S"
)
_UNDER = re.compile(r"\s+\d+:\d+\s+(?:error|warning)\s+\S")  # eslint, under a bare path line
_WHOLE = re.compile(
    r"(?:(?:\[(?:warn|error)\]|Would reformat:) (.+)|Diff in (.+?)(?: at line |:)\d+.*)"
)  # prettier, ruff format, rustfmt


def problem_files(output: str) -> list[str]:
    """The path of each problem as the tool wrote it, in output order. ``output`` is clean
    (``output.clean``). Some are no files, such as a sentence with a colon: the caller keeps
    those that it knows."""
    found: list[str] = []
    above = ""
    for full in output.split("\n"):
        line = full[:LINE_CHARS].rstrip()
        if _UNDER.match(line):
            found.append(above)
        elif match := _ARROW.match(line) or _PLAIN.match(line):
            found.append(match[1])
        elif match := _WHOLE.fullmatch(line):
            found.append(match[1] or match[2])
        if line and not line[0].isspace():
            above = line
    return [path for path in found if path]
