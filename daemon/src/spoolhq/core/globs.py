"""Matching repo-relative paths against globs part by part, unlike ``fnmatch``, whose
``*`` also crosses ``/``."""

from fnmatch import fnmatchcase
from functools import cache


def glob_matches(glob: str, path: str) -> bool:
    """Whether repo-relative ``path`` matches ``glob``, part by part: ``*``, ``?`` and
    ``[...]`` stay within one folder, ``**`` spans any number of them."""
    pattern, parts = glob.split("/"), path.split("/")

    @cache  # ticket text is untrusted: many ``**`` must not make this exponential
    def match(i: int, j: int) -> bool:
        if i == len(pattern):
            return j == len(parts)
        if pattern[i] == "**":
            return any(match(i + 1, k) for k in range(j, len(parts) + 1))
        return j < len(parts) and fnmatchcase(parts[j], pattern[i]) and match(i + 1, j + 1)

    return match(0, 0)
