"""An effort level per role: the check, what is written back, and each role's runner (T176)."""

from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.projects import ProjectError, load_project, parse_project, save_project
from tests.services.projects.test_workspace import valid_data, write_project

FILE = """\
name: demo
repo: {repo}
agents:
  default: claude-agent-sdk
  reviewer: codex-cli        # a second opinion
  implementer:
    effort: high   # the rest is the default's
"""
ENDPOINT = "a custom endpoint takes no effort level; remove it"
CODEX = "use low, medium, high or xhigh"
CLAUDE = "use low, medium, high, xhigh or max"


def parsed(repo: Path, agents: dict[str, Any]) -> Any:
    return parse_project("demo", {**valid_data(repo), "agents": agents}).agents


def test_an_effort_alone_is_kept_and_a_plain_name_stays_one(
    projects_dir: Path, git_repo: Path
) -> None:
    path = write_project(projects_dir, FILE.format(repo=git_repo))
    before = path.read_bytes()
    project = load_project("demo", projects_dir=projects_dir)
    assert project.agents.backend_for("implementer") == "claude-agent-sdk"
    assert project.agents.effort_for("implementer") == "high"
    assert project.agents.effort_for("reviewer") is None
    save_project(project, projects_dir=projects_dir)
    assert path.read_bytes() == before
    dumped = project.model_dump(mode="json", exclude_unset=True)["agents"]
    assert (dumped["reviewer"], dumped["implementer"]) == ("codex-cli", {"effort": "high"})


def test_three_roles_get_three_efforts(git_repo: Path) -> None:
    agents = parsed(
        git_repo,
        {
            "planner": {"model": "m", "effort": "max"},
            "implementer": {"backend": "claude-agent-sdk", "effort": "low"},
            "reviewer": {"backend": "codex-cli", "effort": "xhigh"},
        },
    )
    runners = [agents.runner_for(role) for role in ("planner", "implementer", "reviewer")]
    assert [(r.name, r.effort) for r in runners] == [
        ("claude-code-cli", "max"),
        ("claude-agent-sdk", "low"),
        ("codex-cli", "xhigh"),
    ]
    assert parsed(git_repo, {}).runner_for("planner").effort is None


@pytest.mark.parametrize(
    ("agents", "message"),
    [
        (
            {"reviewer": {"backend": "codex-cli", "effort": "max"}},
            f"codex-cli has no level 'max'; {CODEX}",
        ),
        (
            {"default": "codex-cli", "reviewer": {"effort": "max"}},
            f"codex-cli has no level 'max'; {CODEX}",
        ),
        ({"reviewer": {"effort": "{huge}"}}, f"claude-code-cli has no level '{{huge}}'; {CLAUDE}"),
        ({"reviewer": {"effort": ""}}, f"claude-code-cli has no level ''; {CLAUDE}"),
        (
            {
                "reviewer": {
                    "backend": "codex-cli",
                    "model": "m",
                    "endpoint": "local-llm",
                    "effort": "low",
                }
            },
            ENDPOINT,
        ),
        (
            {
                "reviewer": {"effort": "low"},
                "backends": {"claude-code-cli": {"base_url": "http://localhost:11434"}},
            },
            ENDPOINT,
        ),
    ],
)
def test_a_level_the_backend_cant_take_is_refused_by_field(
    git_repo: Path, agents: dict[str, Any], message: str
) -> None:
    with pytest.raises(ProjectError) as caught:
        parsed(git_repo, agents)
    assert str(caught.value) == f"project.yaml: agents.reviewer.effort: {message}"


def test_every_wrong_role_is_named(git_repo: Path) -> None:
    role = {"effort": "max"}
    with pytest.raises(ProjectError) as caught:
        parsed(git_repo, {"default": "codex-cli", "planner": role, "implementer": role})
    fields = [line.split(": ")[1] for line in str(caught.value).splitlines()]
    assert fields == ["agents.planner.effort", "agents.implementer.effort"]
