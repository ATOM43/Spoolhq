"""How an acceptance case's values meet a response: the expected ``json`` against the actual
one, and the placeholders that an earlier step's response fills. Nothing here sends a request.
"""

import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from spoolhq.services.gates.cases import BIND_REF, STEP_REF, Select

OUTPUT_CHARS = 400
"""How much of a mismatching value, response or stdout a failure line quotes (decision 664)."""


def subset_mismatch(expected: Any, actual: Any, where: str = "$") -> str | None:
    """The path to the first place ``actual`` doesn't match ``expected``, with both values,
    or ``None``. The whole rule, with no modes: a list matches a list of the same length
    item by item, in order; an object matches when every key it names is present and
    matches (others are ignored); a scalar or ``null`` must be equal and of the same type
    (``1`` is neither ``"1"``, ``1.0`` nor ``true``)."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return f"{where}: expected an object, got {_brief(actual)}"
        for key, value in expected.items():
            if key not in actual:
                return f"{where}.{key}: missing, expected {_brief(value)}"
            if found := subset_mismatch(value, actual[key], f"{where}.{key}"):
                return found
        return None
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return f"{where}: expected a list, got {_brief(actual)}"
        if len(expected) != len(actual):
            return f"{where}: expected {len(expected)} items, got {len(actual)}: {_brief(actual)}"
        for index, (want, got) in enumerate(zip(expected, actual, strict=True)):
            if found := subset_mismatch(want, got, f"{where}[{index}]"):
                return found
        return None
    if type(expected) is not type(actual) or expected != actual:
        return f"{where}: expected {_brief(expected)}, got {_brief(actual)}"
    return None


def _brief(value: Any) -> str:
    """``value`` as JSON, at most ``OUTPUT_CHARS`` characters, marked when cut."""
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= OUTPUT_CHARS:
        return text
    return f"{text[:OUTPUT_CHARS]}… (truncated, {len(text):,} characters)"


def fill(
    value: Any,
    ids: dict[int, Any],
    *,
    in_path: bool = False,
    bound: Mapping[str, Any] | None = None,
) -> Any:
    """``value`` with each ``{{stepN.id}}`` replaced by step N's id and each ``{{name}}`` by
    the value a ``select`` bound: a string that is only the placeholder becomes the value
    itself (a number stays a number); in a path it is percent-encoded as one segment, so
    ``/``, ``?`` or ``#`` can't change the route. KeyError names a step that returned no id.
    ``cases.py`` already refused a ``{{name}}`` that isn't a whole body value or isn't bound."""
    bound = bound or {}
    if isinstance(value, dict):
        return {key: fill(item, ids, bound=bound) for key, item in value.items()}
    if isinstance(value, list):
        return [fill(item, ids, bound=bound) for item in value]
    if not isinstance(value, str):
        return value
    if not in_path:
        if whole := STEP_REF.fullmatch(value):
            return ids[int(whole[1])]
        if whole := BIND_REF.fullmatch(value):
            return bound[whole[1]]

    def text(found: Any) -> str:
        shown = found if isinstance(found, str) else json.dumps(found)
        return quote(shown, safe="") if in_path else shown

    value = STEP_REF.sub(lambda ref: text(ids[int(ref[1])]), value)
    return BIND_REF.sub(lambda ref: text(bound[ref[1]]), value) if in_path else value


def select_value(chosen: Select, found: Any) -> tuple[Any, str | None]:
    """The bound value of ``chosen`` on the response ``found``, or why there is none: the
    response is not a list, not exactly one element matches ``where`` (by the json rule),
    or the matched ``field`` is missing, not a scalar, or holds a control character."""
    where = _brief(chosen.where)
    if not isinstance(found, list):
        kind = {dict: "an object", type(None): "not JSON or null"}.get(type(found), _brief(found))
        return None, f"select needs a JSON list, but the response was {kind}"
    matches = [row for row in found if subset_mismatch(chosen.where, row) is None]
    if len(matches) != 1:
        return None, f"select where {where} matched {len(matches)} elements, not exactly 1"
    if chosen.field not in matches[0]:
        return None, f"select where {where}: the element has no field '{chosen.field}'"
    value = matches[0][chosen.field]
    if value is None or isinstance(value, dict | list):
        return None, f"select where {where}: '{chosen.field}' is {_brief(value)}, not a value"
    if isinstance(value, str) and any(ord(c) < 32 or 127 <= ord(c) < 160 for c in value):
        return None, f"select where {where}: '{chosen.field}' holds a control character"
    return value, None
