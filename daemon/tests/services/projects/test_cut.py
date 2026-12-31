"""``project.yaml`` cut in two and joined again."""

import pytest

from spoolhq.services.projects.cut import cut_settings, join_settings
from spoolhq.services.projects.yaml_io import parse, to_plain

FULL = """\
# Header.
name: demo
repo: /x

# Placeholders.
commands:
  test: "just test"
agents:
  implementer: {model: haiku}
  # The end of the agents.
limits: {}

gates:
  # Mine.
  sandbox:
    network: [smoke]
  coverage_floor: 80
run:
  unattended: true
# The end.
"""


@pytest.mark.parametrize(
    "text",
    [
        FULL,
        FULL.replace("\n", "\r\n"),
        FULL.rstrip("\n"),
        FULL.replace("  coverage_floor: 80\n", ""),
        FULL.replace("  # Mine.\n  sandbox:\n    network: [smoke]\n", ""),
        "name: demo\nrepo: /x\n",
        "name: demo\nrepo: /x\ncommands:\n  test: |\n    one\n\n    # not a comment\nrun: {}\n",
    ],
)
def test_joined_again_it_is_the_same_text(text: str) -> None:
    local, shared = cut_settings(text)
    assert "repo: /x" in local and "plan: repository" in local
    assert not {"name", "repo", "agents", "run", "plan"} & set(parse(shared) or {})
    assert join_settings(local, shared) == text


@pytest.mark.parametrize(
    "text",
    [
        '{"name": "demo", "repo": "/x", "gates": {"coverage_floor": 1, "sandbox": {}}}',
        "name: demo\nrepo: /x\ngates: {coverage_floor: 1, sandbox: {network: [smoke]}}\n",
        "name: demo\nrepo: /x\ncommands: &a {test: t}\nlimits: {}\ntemplate: {inputs: *a}\n",
        "limits: {gate_retries: 1}\nrun: {}\nname: demo\nrepo: /x\n",
        "name: demo\nrepo: /x\nplan: machine\n",
    ],
)
def test_what_cannot_be_cut_by_lines_keeps_its_values(text: str) -> None:
    before = to_plain(parse(text))
    local, shared = cut_settings(text)
    assert "&" not in shared and "*" not in shared  # refused in the repository's file
    before.pop("plan", None)
    assert to_plain(parse(join_settings(local, shared))) == before


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# agents:\n#   endpoint: secret\nlimits: {}\n", "limits: {}\n"),
        ("limits: {}\n\n# agents:\n#   endpoint: secret\n", "limits: {}\n"),
        (
            "gates:\n  coverage_floor: 80\n  # sandbox:\n  #   network: [secret]\n",
            "gates:\n  coverage_floor: 80\n",
        ),
    ],
)
def test_a_setting_that_is_commented_out_stays_on_this_machine(text: str, expected: str) -> None:
    text = f"name: demo\nrepo: /x\n{text}"
    local, shared = cut_settings(text)
    assert "secret" in local and shared == expected
    assert to_plain(parse(join_settings(local, shared))) == to_plain(parse(text))


def test_a_local_setting_in_a_comment_between_others_costs_the_comments() -> None:
    text = "name: d\nrepo: /x\nlimits:\n  gate_retries: 1\n  # git: secret\n  review_retries: 1\n"
    local, shared = cut_settings(text)
    assert "secret" not in shared and parse(shared)["limits"] == {
        "gate_retries": 1,
        "review_retries": 1,
    }
    assert to_plain(parse(join_settings(local, shared))) == to_plain(parse(text))
