"""What is taken from an agent's answer: places, limits, texts and ids."""

import json
from typing import Any

import pytest

from spoolhq.services.audit import Look
from spoolhq.services.audit.answer import Code, Read, parse_answer
from spoolhq.services.planner import Unreadable
from tests.conftest import run_git
from tests.repo_plan import LINK, commit_special
from tests.services.audit.conftest import AWS, TARGET, TOKEN, World, block, said
from tests.services.audit.test_pick import look

pytestmark = pytest.mark.integration
HIDDEN = "qZ7wX3vB9nM1kL5jH8gF2dS4aP6oI0uY"


def one(**fields: Any) -> dict[str, Any]:
    base = {"kind": "layers", "severity": "high", "file": "a.py", "line": 1, "quote": "x = 1"}
    return {**base, "text": "It is wrong.", **fields}


@pytest.fixture
def at(world: World) -> Look:
    lines = [*("x = 1", "  twice()", "", "y = 2"), *("pad = 0",) * 60, "twice()", "\tlast(1,  2)"]
    world.commit(
        {
            "a.py": "\n".join(lines) + "\n",
            "crlf.py": "one = 1\r\ntwo = 2\r\n",
            "latin.py": b"name = 'caf\xe9'\nz = 1\n",
            "secret.py": f'k = "{AWS}"\nz = "{HIDDEN}"\n',
            "key.py": "-----BEGIN RSA PRIVATE KEY-----\n" + f"{'Ab1' * 20}\n" * 8 + "end = 1\n",
            "long.py": "v = '" + "w" * 900 + "'\n",
        }
    )
    commit_special(world.repo, "link.py", LINK, "a.py")
    commit_special(world.repo, "out", LINK, "../elsewhere")
    run_git(world.repo, "reset", "--quiet", "--hard")
    return look(world)


def parse(at: Look, *findings: Any, **fields: Any) -> Read:
    return parse_answer(block(said(*findings, **fields)), Code(at), {"0" * 12})


@pytest.mark.parametrize(
    ("fields", "line"),
    [
        ({}, 1),
        ({"quote": "twice()", "line": 9}, 2),
        ({"quote": "twice()", "line": 60}, 65),
        ({"quote": "y = 2", "line": 9_999}, 4),
        ({"quote": "   y = 2\t", "line": -5}, 4),
        ({"file": "./a.py", "quote": "x ="}, 1),
        ({"file": "crlf.py", "quote": "two = 2"}, 2),
        ({"file": "crlf.py", "quote": "two = 2\r\n"}, 2),
        ({"file": "latin.py", "quote": "name = 'caf\ufffd'"}, 1),
        ({"file": "latin.py", "quote": "z = 1"}, 2),
        ({"file": "long.py", "quote": "v = '" + "w" * 900 + "'"}, 1),
    ],
)
def test_the_nearest_place_with_the_quote(at: Look, fields: dict[str, Any], line: int) -> None:
    (found,) = parse(at, one(**fields)).findings
    assert found.line == line and found.source == "read" and len(found.quote or "") <= 200


@pytest.mark.parametrize(
    "fields",
    [
        {"quote": "not there"},
        {"quote": "x  =  1"},
        {"quote": "x = 1\ny = 2"},
        {"quote": " "},
        {"file": "gone.py"},
        {"file": "link.py"},
        {"file": "../a.py"},
        {"file": "/a.py"},
        {"file": ""},
        {"text": " "},
        {"kind": "style"},
        {"severity": "worst"},
        {"kind": "duplicate"},
        {"kind": "duplicate", "places": [{"file": "a.py", "line": 1, "quote": "nope"}]},
        {"kind": "duplicate", "places": [{"file": "a.py", "line": 1, "quote": "x = 1"}]},
    ],
)
def test_what_names_no_place_is_dropped(at: Look, fields: dict[str, Any]) -> None:
    read = parse(at, one(**fields), one(), "text")
    assert len(read.findings) == 1 and read.dropped == 2


def test_a_duplicate_names_the_other_places(at: Look) -> None:
    places = [{"file": "crlf.py", "line": 9, "quote": "two = 2"}, {"file": "no", "quote": "x"}]
    (found,) = parse(at, one(kind="duplicate", places=places)).findings
    assert [(p.file, p.line) for p in found.places] == [("crlf.py", 2)]


def test_the_id_is_of_the_kind_the_file_and_the_quote_without_blanks(at: Look) -> None:
    first = one(quote="last(1,  2)", line=66)
    same = one(quote="\tlast(1,  2)", severity="low", text="Other words.")
    (found,) = parse(at, first).findings
    assert found.quote == "last(1, 2)" and parse(at, same).findings[0].id == found.id
    assert parse(at, one(kind="security", quote="last(1,  2)")).findings[0].id != found.id
    assert len(parse(at, first, same).findings) == 1


def test_secrets_are_kept_nowhere(at: Look) -> None:
    read = parse(
        at,
        one(file="secret.py", quote=f'k = "{AWS}"', text=f"It has {TOKEN} in it"),
        one(file="secret.py", quote=f'z = "{HIDDEN}"'),
        one(file="key.py", quote="Ab1" * 20, line=7),
        target={**TARGET, "summary": f"{AWS} again", "rules": [TOKEN]},
    )
    assert [item.quote for item in read.findings] == ["[redacted]"] * 3
    assert len({item.id for item in read.findings}) == 3
    text = str(read)
    assert not any(value in text for value in (AWS, TOKEN, HIDDEN, "Ab1Ab1"))


def test_the_limits(at: Look) -> None:
    folders = [{"path": f"src/p{n}", "what": "w" * 900} for n in range(30)]
    bad = ["../x", "/etc", "a/../../b", "C:/x", "a\\b", ".git/hooks", "out/x", "~/x", ""]
    target = {
        "keep": True,
        "summary": "s" * 2_000,
        "folders": [*({"path": path, "what": "w"} for path in bad), *folders],
        "rules": ["r" * 900] * 20,
    }
    many = [one(text=f"{'t' * 900}", quote="pad = 0", kind="layers")] * 39
    read = parse(at, *many, one(), one(quote="y = 2"), target=target)
    assert [item.quote for item in read.findings] == ["x = 1", "pad = 0"]  # the 41st isn't read
    assert len(read.findings[1].text) == 400
    assert [f.path for f in read.target.folders] == [f"src/p{n}" for n in range(20)]
    assert len(read.target.rules) == 10 and len(read.target.rules[0]) == 250
    assert len(read.target.summary) == 800


def test_only_what_was_asked_about_counts(at: Look) -> None:
    earlier: list[Any] = [{"id": "0" * 12, "state": "fixed"}, {"id": "0" * 12, "state": "maybe"}, 3]
    earlier.append({"id": "1" * 12, "state": "fixed"})
    read = parse(at, earlier=earlier)
    assert list(read.earlier) == ["0" * 12] and read.earlier["0" * 12].state == "fixed"


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("nothing", "no <audit> block"),
        ("<audit>{</audit>", "not valid JSON"),
        ("<audit>[]</audit>", "the JSON"),
        (f"<audit>{json.dumps({'findings': []})}</audit>", "target"),
        (block(said(target={**TARGET, "summary": " "})), "summary"),
        (block(said(findings=3)), "findings"),
    ],
)
def test_an_answer_that_cannot_be_read(at: Look, text: str, error: str) -> None:
    with pytest.raises(Unreadable, match=error):
        parse_answer(text, Code(at), set())
