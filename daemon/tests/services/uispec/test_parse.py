import time

import pytest

from spoolhq.services.uispec import CODES, ParsedUiSpec, Shell, Source, UiSpec, parse_ui_spec
from spoolhq.services.uispec.parse import EXPECTED
from tests.conftest import FIXTURES_DIR

EXAMPLE = (FIXTURES_DIR / "uispec" / "example.md").read_text("utf-8")
LONG = "x" * 200
CUT = "x" * 79 + "…"
SCREEN = "## Screen: extra\nroute: /extra\nstatus: new\nfrom: demands\nreference: none\n\nText.\n"
SOURCE = "source: frontend/src/pages/compare/ui/ComparePage.tsx\n"
ALLOWED = "Shell, Tokens, Components, Flows, Assumptions, 'Screen: <id>' or No UI"
ID_RULE = (
    "the id must be lower-case letters, digits and hyphens, not start with a hyphen, "
    "and have at most 40 characters"
)
NOT_ALONE = "reference none must stand alone, without a mark or another reference"
FIELDS = "the fields are route, status, reference, from, source"


def found(text: str) -> list[tuple[str, int, str]]:
    return [(p.code, p.line, p.message) for p in parse_ui_spec(text).problems]


def spec_of(parsed: ParsedUiSpec) -> UiSpec:
    assert parsed.spec is not None, parsed.problems
    return parsed.spec


def test_the_example_parses_without_a_problem() -> None:
    parsed = parse_ui_spec(EXAMPLE)
    spec = spec_of(parsed)
    assert parsed.problems == ()
    assert [(s.name, s.line) for s in spec.shared] == [
        ("Shell", 3),
        ("Tokens", 14),
        ("Components", 17),
        ("Flows", 20),
        ("Assumptions", 23),
    ]
    revisions, compare, demands = spec.screens
    assert (revisions.id, revisions.line, revisions.status) == ("revisions", 26, "changed")
    assert revisions.sources == (Source("frontend/src/pages/revisions/ui/RevisionsPage.tsx", 29),)
    assert spec.shell == Shell("changed", (Source("frontend/src/app/AppShell.tsx", 5),))
    assert (compare.status, compare.references) == ("existing", ())
    assert (demands.route, demands.from_screens) == ("/demands", ("revisions",))
    (reference,) = demands.references
    assert (reference.path, reference.mark, reference.line) == (
        "docs/ui/references/demands.png",
        "target",
        48,
    )
    pieces = [*spec.shared, *spec.screens]
    assert "# UI spec\n\n" + "".join(piece.text for piece in pieces) == EXAMPLE


# What to replace in the example, by what, and the one problem that gives. The "|" in a
# message stands for ", line <line>: ".
CASES = [
    ("Text 14 px.", "\n```", "unclosed-fence", 16, "code block, line 16: is never closed"),
    (
        "## Assumptions",
        f"## {LONG}",
        "unknown-section",
        23,
        f"section '{CUT}', line 23: the name must be {ALLOWED}",
    ),
    (
        "## Assumptions",
        "## FLOWS",
        "duplicate-section",
        23,
        "Flows, line 23: is already on line 20",
    ),
    (
        EXAMPLE[EXAMPLE.index("## Shell") : EXAMPLE.index("## Tokens")],
        "",
        "missing-shell",
        1,
        "the file has no '## Shell' section",
    ),
    (
        "## Shell\nstatus: changed\n",
        "## Shell\n",
        "missing-field",
        3,
        "Shell, line 3: status is missing: add 'status: existing', 'status: changed' or "
        "'status: new' directly under the heading, and a blank line before the text",
    ),
    (
        "source: frontend/src/app/AppShell.tsx\n",
        "",
        "missing-source",
        4,
        "Shell, line 4: status changed needs at least one 'source: …' line",
    ),
    (
        "source: frontend/src/app/AppShell.tsx",
        "source: /AppShell.tsx",
        "bad-path",
        5,
        "Shell, line 5: source '/AppShell.tsx' must be relative to the repository",
    ),
    (
        "AppShell.tsx\n",
        "AppShell.tsx\nroute: /\n",
        "unknown-field",
        6,
        "Shell, line 6: unknown field 'route'; the fields are status, source",
    ),
    (
        "AppShell.tsx\n",
        "AppShell.tsx\nstatus: new\n",
        "duplicate-field",
        6,
        "Shell, line 6: status is already on line 4",
    ),
    (
        "Left navigation: a new entry, Demands, after Compare.",
        "",
        "missing-text",
        11,
        "Shell, line 11: a changed shell needs a '### Change' part with text",
    ),
    (
        EXAMPLE[EXAMPLE.index("status: changed") : EXAMPLE.index("## Tokens")],
        " \n",
        "empty-shell",
        3,
        "Shell, line 3: must not be empty",
    ),
    (
        "## Screen: compare",
        "## Screen: Compare",
        "bad-screen-id",
        38,
        f"screen 'Compare'|{ID_RULE}",
    ),
    ("## Screen: compare", "## Screen:", "bad-screen-id", 38, f"screen ''|{ID_RULE}"),
    (
        "## Screen: compare",
        "## Screen: revisions",
        "duplicate-screen",
        38,
        "screen 'revisions'|is already on line 26",
    ),
    (
        "from: revisions\n",
        "from: revisions\nA table.\n",
        "not-a-field",
        48,
        "screen 'demands'|'A table.' is not a field; text starts after a blank line",
    ),
    (
        "from: revisions",
        "from: revisions\nForm: revisions",
        "unknown-field",
        48,
        f"screen 'demands'|unknown field 'Form'; {FIELDS}",
    ),
    (
        "from: revisions",
        "from: revisions\nStatus: new",
        "duplicate-field",
        48,
        "screen 'demands'|status is already on line 46",
    ),
    (
        "from: revisions",
        "from: revisions\nroute: /x",
        "duplicate-field",
        48,
        "screen 'demands'|route is already on line 45",
    ),
    *(
        (
            line + "\n",
            "",
            "missing-field",
            44,
            f"screen 'demands'|{key} is missing: add a '{key}: …' line directly under the heading",
        )
        for key, line in [
            ("route", "route: /demands"),
            ("status", "status: new"),
            ("reference", "reference: docs/ui/references/demands.png (target)"),
        ]
    ),
    *(
        (
            "route: /demands",
            f"route: {value}",
            "bad-route",
            45,
            f"screen 'demands'|route must be a path like /projects/:id, or none, not '{shown}'",
        )
        for value, shown in [
            ("demands", "demands"),
            ("/a b", "/a b"),
            ("", ""),
            ("/a\x07", "/a\ufffd"),
        ]
    ),
    (
        "status: new",
        "status: planned",
        "bad-status",
        46,
        "screen 'demands'|status must be existing, changed or new, not 'planned'",
    ),
    (
        "reference: none",
        "reference: none (current)",
        "bad-reference",
        42,
        f"screen 'compare'|{NOT_ALONE}",
    ),
    (
        "from: revisions",
        "from: revisions\nreference: none",
        "bad-reference",
        48,
        f"screen 'demands'|{NOT_ALONE}",
    ),
    (
        "reference: none",
        "reference: a.png (target)",
        "bad-mark",
        42,
        "screen 'compare'|a reference of status existing needs (current) after 'a.png'",
    ),
    (
        "revisions.png (current)",
        "revisions.png",
        "bad-mark",
        30,
        "screen 'revisions'|a reference of status changed needs (current) or (target) after "
        "'docs/ui/references/revisions.png'",
    ),
    (
        "demands.png (target)",
        "demands.png (current)",
        "bad-mark",
        48,
        "screen 'demands'|a reference of status new needs (target) or no mark after "
        "'docs/ui/references/demands.png'",
    ),
    *(
        (
            "from: revisions",
            f"from: revisions\nreference: {path}",
            "bad-path",
            48,
            f"screen 'demands'|reference {why}",
        )
        for path, why in [
            ("", "'' is empty: it must be a path in the repository"),
            ("/a.png", "'/a.png' must be relative to the repository"),
            ("C:/a.png", "'C:/a.png' must be relative to the repository"),
            ("a\\b.png", "'a\\b.png' must use / and not a backslash"),
            ("a/../b.png", "'a/../b.png' must not contain '..'"),
            ("a\x1b.png", "'a\ufffd.png' must not contain control characters"),
        ]
    ),
    (
        "source: frontend/src/pages/compare",
        "source: ../compare",
        "bad-path",
        41,
        "screen 'compare'|source '../compare/ui/ComparePage.tsx' must not contain '..'",
    ),
    (
        "from: revisions",
        "from: demands",
        "bad-from",
        47,
        "screen 'demands'|from must name another screen, and 'demands' is this screen itself",
    ),
    (
        "from: revisions",
        "from: revision",
        "bad-from",
        47,
        "screen 'demands'|from must name another screen, and 'revision' is not in the file",
    ),
    (
        SOURCE,
        "",
        "missing-source",
        40,
        "screen 'compare'|status existing needs at least one 'source: …' line",
    ),
    (
        "from: revisions",
        "from: revisions\nsource: a.tsx",
        "unexpected-source",
        48,
        "screen 'demands'|a new screen has no source",
    ),
    (
        EXAMPLE[EXAMPLE.index("A DataTable") :],
        "",
        "missing-text",
        44,
        "screen 'demands'|a new screen needs text after its fields and a blank line",
    ),
    (
        "### Change\nA failed",
        "#### Change\nA failed",
        "missing-text",
        26,
        "screen 'revisions'|a changed screen needs a '### Change' part with text",
    ),
    (
        "A table of revisions with their verdicts.",
        "",
        "missing-text",
        32,
        "screen 'revisions'|a changed screen needs a '### Today' part with text",
    ),
    (
        "## Tokens\n",
        "### Tokens\n",
        "missing-section",
        1,
        "the file has no '## Tokens' section",
    ),
    (
        "route: /demands",
        "route: /compare",
        "same-route",
        45,
        "screen 'demands'|screen 'compare' has the same route '/compare'",
    ),
    (
        "# UI spec\n",
        "# UI spec\nHello.\n",
        "stray-text",
        2,
        "start of the file, line 2: no ticket gets the text before the first '##' section",
    ),
]


@pytest.mark.parametrize(("old", "new", "code", "line", "message"), CASES)
def test_one_mistake_is_one_problem(old: str, new: str, code: str, line: int, message: str) -> None:
    assert EXAMPLE.count(old) == 1
    message = message.replace("|", f", line {line}: ")
    parsed = parse_ui_spec(EXAMPLE.replace(old, new))
    assert [(p.code, p.line, p.message) for p in parsed.problems] == [(code, line, message)]
    assert parsed.problems[0].level == CODES[code]
    assert (parsed.spec is None) == (CODES[code] == "error")


def test_all_mistakes_are_reported_at_once_sorted_by_line() -> None:
    text = (
        EXAMPLE.replace("## Assumptions", "## Guesses")
        .replace("### Change\nA failed", "A failed")
        .replace("status: existing", "status: old")
        .replace("from: revisions", "from: nowhere")
        .replace("route: /demands", "route: demands")
    )
    assert [(code, line) for code, line, _ in found(text)] == [
        ("unknown-section", 23),
        ("missing-text", 26),
        ("bad-status", 39),
        ("bad-route", 44),
        ("bad-from", 46),
    ]


NEEDS_TEXT = "Shell, line 1: the shell of status {} needs text after its fields and a blank line"


@pytest.mark.parametrize(
    ("shell", "problems"),
    [
        ("status: existing\nsource: a.tsx\nsource: b.tsx\n\nA header.", []),
        ("status: new\n\nA header.", []),
        ("status: existing\nsource: a.tsx", [("empty-shell", 1, NEEDS_TEXT.format("existing"))]),
        ("status: new\n", [("empty-shell", 1, NEEDS_TEXT.format("new"))]),
        (
            "status: new\nsource: a.tsx\n\nA header.",
            [("unexpected-source", 3, "Shell, line 3: a new shell has no source")],
        ),
        (
            "status: old\n\nA header.",
            [
                (
                    "bad-status",
                    2,
                    "Shell, line 2: status must be existing, changed or new, not 'old'",
                )
            ],
        ),
    ],
)
def test_the_shells_statuses(shell: str, problems: list[tuple[str, int, str]]) -> None:
    text = f"## Shell\n{shell}\n" + "".join(f"## {n}\nx\n" for n in EXPECTED)
    assert found(text) == problems


def test_a_new_screen_needs_a_way_in_from_one_that_exists() -> None:
    def codes(*screens: tuple[str, str], text: str = EXAMPLE) -> list[tuple[str, str]]:
        for screen_id, leads in screens:
            text += "\n" + SCREEN.replace("extra", screen_id).replace("from: demands\n", leads)
        return [(p.code, p.section) for p in parse_ui_spec(text).problems]

    assert codes(("a", "")) == [("not-reachable", "screen 'a'")]
    # Over other new screens, in any order.
    assert codes(("a", "from: b\n"), ("b", "from: demands\n")) == []
    assert codes(("a", "from: b\n"), ("b", "from: a\n")) == [
        ("not-reachable", "screen 'a'"),
        ("not-reachable", "screen 'b'"),
    ]
    # One wrong 'from' is one mistake, also for the screens behind it.
    assert codes(("a", "from: x\n"), ("b", "from: a\n")) == [("bad-from", "screen 'a'")]
    # Where nothing exists yet, 'from' is optional.
    only_new = EXAMPLE[: EXAMPLE.index("## Screen: revisions")]
    assert codes(("a", ""), ("b", ""), text=only_new) == []


def test_sections_after_an_unclosed_fence_are_still_checked() -> None:
    text = EXAMPLE.replace("Text 14 px.", "\n```").replace("status: new", "status: soon")
    assert [code for code, _, _ in found(text)] == ["unclosed-fence", "bad-status"]


def test_a_heading_in_a_code_fence_is_text() -> None:
    fenced = "````md\n## Screen: x\n```\n### Today\n~~~\n````\n```inline```\n"
    parsed = parse_ui_spec(EXAMPLE.replace("Button, Field", fenced + "Button, Field"))
    spec = spec_of(parsed)
    assert parsed.problems == ()
    assert [screen.id for screen in spec.screens] == ["revisions", "compare", "demands"]
    assert fenced in spec.shared[2].text


def test_names_and_keys_ignore_case_and_none_is_a_route() -> None:
    text = (
        EXAMPLE.replace("## Shell", "## SHELL")
        .replace("## Screen: demands", "## screen: demands")
        .replace("route: /demands", "Route: none")
        .replace("route: /compare", "route: none")
        .replace("### Today", "### today")
        .replace("demands.png (target)", "demands.png")
    )
    parsed = parse_ui_spec(text)
    assert parsed.problems == ()
    spec = spec_of(parsed)
    assert spec.shared[0].name == "Shell"
    assert [screen.route for screen in spec.screens] == ["/revisions", None, None]
    assert spec.screens[2].references[0].mark == "target"


def test_windows_line_endings_and_a_byte_order_mark_change_nothing() -> None:
    plain = spec_of(parse_ui_spec(EXAMPLE))
    parsed = parse_ui_spec("\ufeff" + EXAMPLE.replace("\n", "\r\n"))
    assert parsed.problems == ()
    spec = spec_of(parsed)
    for one, other in zip(
        [*spec.shared, *spec.screens], [*plain.shared, *plain.screens], strict=True
    ):
        assert (one.line, one.text) == (other.line, other.text.replace("\n", "\r\n"))
    assert [(s.route, s.status, s.references) for s in spec.screens] == [
        (s.route, s.status, s.references) for s in plain.screens
    ]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_shared_limit(newline: str) -> None:
    size = sum(len(section.text) for section in spec_of(parse_ui_spec(EXAMPLE)).shared)

    def padded(extra: int) -> str:
        text = EXAMPLE.replace("Button,", "x" * (6_000 - size + extra) + "Button,")
        return text.replace("\n", newline)

    assert found(padded(0)) == []
    message = "the shared sections have 6001 characters together, at most 6000"
    # Assumptions is the section that crosses it.
    assert found(padded(1)) == [("shared-too-long", 23, f"Assumptions, line 23: {message}")]


def test_the_screen_limit() -> None:
    size = len(spec_of(parse_ui_spec(EXAMPLE)).screens[2].text)
    assert found(EXAMPLE + "x" * (5_000 - size)) == []
    message = "screen 'demands', line 44: has 5001 characters, at most 5000"
    assert found(EXAMPLE + "x" * (5_001 - size)) == [("screen-too-long", 44, message)]


def test_the_number_of_screens() -> None:
    more = [SCREEN.replace("extra", f"extra-{number}") for number in range(58)]
    assert found(EXAMPLE + "".join(more[:57])) == []
    line = EXAMPLE.count("\n") + 57 * SCREEN.count("\n") + 1
    message = f"screen 'extra-57', line {line}: the file has 61 screens, at most 60"
    assert found(EXAMPLE + "".join(more)) == [("too-many-screens", line, message)]


def test_no_ui() -> None:
    text = "# UI spec\n\n## No UI\nThe task is a command-line tool.\n"
    assert parse_ui_spec(text) == ParsedUiSpec(UiSpec(no_ui="The task is a command-line tool."), ())
    assert found("## No UI\n\n") == [
        ("empty-no-ui", 1, "No UI, line 1: needs the reason why the task has no UI")
    ]
    alone = "No UI, line 3: can't stand next to any other section"
    for other in ["## Shell\nA header.\n", SCREEN.replace("from: demands\n", "")]:
        assert found(text + other) == [("no-ui-not-alone", 3, alone)]


def test_fields_are_read_past_the_screen_limit_but_stray_lines_are_not_listed() -> None:
    stray = "a: \n" * 2_000
    text = EXAMPLE.replace("route: /demands\n", stray + "route: demands\n")
    codes = [code for code, _, _ in found(text)]
    assert codes == ["screen-too-long", *["unknown-field"] * 1_250, "bad-route"]


ONE_MB = 1_000_000


@pytest.mark.parametrize(
    "text",
    [
        "",
        " \n\t\n  ",
        " " * ONE_MB,
        "#" * ONE_MB,
        "#\n" * (ONE_MB // 2),
        "a: " * (ONE_MB // 3),
        "a: \n" * (ONE_MB // 4),
        "## Screen: a\n" + "a: \n" * (ONE_MB // 4),
        "`" * ONE_MB,
        "## Screen: a\nsource: " + "../" * (ONE_MB // 3),
        "## \x00\x1b\x85\u2028\ud800\n\x07: \x07\n## Screen: \x00\nroute: \x00\n\x00\n",
    ],
    ids=lambda text: f"{text[:12]!r}-{len(text)}",
)
def test_hostile_text_is_refused_quickly(text: str) -> None:
    # CPU time: the other test workers don't count. Linear is 0.3 s here and 1.2 s on a slow CI
    # machine; quadratic would be minutes.
    start = time.process_time()
    parsed = parse_ui_spec(text)
    assert time.process_time() - start < 5
    assert parsed.spec is None
    assert all(problem.line >= 1 for problem in parsed.problems)
    assert all(problem.message.isprintable() for problem in parsed.problems[:100])
