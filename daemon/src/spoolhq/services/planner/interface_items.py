"""Routes and commands a ticket declares that none of its "Done when" items names.

Only the part of an interface line before ``→`` declares something. Items are searched for
the declared words, never read for their meaning.
"""

import re
from collections.abc import Iterator, Sequence

from spoolhq.services.planner.criteria import HTTP_METHODS, PLACEHOLDER_RE, route_matches

_ARROW_RE = re.compile(r"→|->")
_SPAN_RE = re.compile(r"`([^`]+)`")
_ROUTE_RE = re.compile(rf"\b({'|'.join(sorted(HTTP_METHODS))})[`\s]+(/[^\s`\"']*)")
_PARAMETER_RE = re.compile(r"[\[{(]*([A-Za-z_][\w.\-]*(?:\[\w*\])?)")


def _routes(text: str) -> Iterator[tuple[str, str, str]]:
    """``(method, path, query)`` of each route in ``text``."""
    for method, target in _ROUTE_RE.findall(text):
        path, _, query = target.partition("?")
        yield method, path.rstrip(".,;:[({)*").rstrip("/") or "/", query


def _command(line: str) -> str:
    """The declared command's words before its first placeholder; empty for prose, which has
    neither a code span nor an arrow."""
    head, *returns = _ARROW_RE.split(line, maxsplit=1)
    span = _SPAN_RE.search(head)
    if span is None and not returns:
        return ""
    words = (span[1] if span else head).split()
    if len(words) < 2:
        return ""
    end = next((n for n, word in enumerate(words) if PLACEHOLDER_RE.search(word)), len(words))
    return " ".join(words[:end])


def untested_interface(interface: Sequence[str], items: Sequence[str]) -> list[str]:
    """``no item names GET /api/x``, ``no item uses status= of GET /api/x`` and so on, once
    each. ``items`` are the ticket's own, without the test command."""
    named = [(method, path) for item in items for method, path, _ in _routes(item)]
    texts = [" ".join(item.split()) for item in items]
    found: list[str] = []
    for line in interface:
        routes = list(_routes(_ARROW_RE.split(line, maxsplit=1)[0]))
        for method, path, query in routes:
            if not any(m == method and route_matches(path, p) for m, p in named):
                found.append(f"no item names {method} {path}")
            for part in query.split("&"):
                name = _PARAMETER_RE.match(part)
                if name and not _mentions(rf"{re.escape(name[1])}=", texts):
                    found.append(f"no item uses {name[1]}= of {method} {path}")
        command = "" if routes else _command(line)
        if command and not _mentions(rf"{re.escape(command)}(?![\w-])", texts):
            found.append(f'no item names "{command}"')
    return list(dict.fromkeys(found))


def _mentions(pattern: str, texts: Sequence[str]) -> bool:
    return any(re.search(rf"(?<![\w-]){pattern}", text) for text in texts)
