import json
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import FakeRunner
from spoolhq.services.gates import SHELL_SYNTAX_ERROR as SHELL_SYNTAX
from spoolhq.services.git import runner as git_runner
from spoolhq.services.projects import (
    DEFAULT_PROTECTED_PATHS,
    Project,
    ProjectError,
    ProjectValidationError,
    has_spec,
    init_project,
    load_project,
    save_project,
    template_description,
)
from spoolhq.services.projects import workspace as workspace_module
from spoolhq.services.projects.model import GatesSettings
from spoolhq.services.projects.yaml_io import parse
from tests.conftest import AGENT_FIXTURES, FakeBackend, patch_module

KNOWN_BACKENDS = "expected one of: claude-code-cli, codex-cli, claude-agent-sdk"
BAD_MODEL = "must be 1 to 100 characters from A-Z a-z 0-9 . _ : / @ - and not start with -"


def valid_data(repo: Path) -> dict[str, Any]:
    return {
        "name": "demo",
        "repo": str(repo),
        "default_branch": "main",
        "commands": {"install": "just install", "lint": "just lint", "test": "just test"},
        "agents": {"default": "claude-code-cli", "budget_per_ticket": {"usd": 5, "tokens": 2000}},
        "tracker": {"kind": "clickup", "list_id": "901"},
    }


def write_project(projects_dir: Path, content: dict[str, Any] | str, name: str = "demo") -> Path:
    folder = projects_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    # JSON is valid YAML, so data-driven tests can write dicts directly.
    text = content if isinstance(content, str) else json.dumps(content)
    path = folder / "project.yaml"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def set_path(data: dict[str, Any], dotted: str, value: Any) -> None:
    *parents, last = dotted.split(".")
    for part in parents:
        data = data.setdefault(part, {})
    data[last] = value


def del_path(data: dict[str, Any], dotted: str) -> None:
    *parents, last = dotted.split(".")
    for part in parents:
        data = data[part]
    del data[last]


def errors_for(projects_dir: Path, data: dict[str, Any] | str) -> list[str]:
    write_project(projects_dir, data)
    with pytest.raises(ProjectValidationError) as excinfo:
        load_project("demo", projects_dir=projects_dir)
    return excinfo.value.errors


def test_valid_project_loads(projects_dir: Path, git_repo: Path) -> None:
    write_project(projects_dir, valid_data(git_repo))
    project = load_project("demo", projects_dir=projects_dir)
    assert project.repo_path == git_repo
    assert project.limits.gate_retries == 3
    assert project.limits.review_retries == 2
    assert (project.limits.max_reviews, project.limits.max_resolutions) == (4, 2)
    assert project.merge_policy.max_diff_lines == 400
    assert project.merge_policy.protected() == list(DEFAULT_PROTECTED_PATHS)
    assert project.git.remote is None
    assert project.context.max_chars == 120_000
    assert (project.context.progress_entries, project.context.decisions_lines) == (3, 20)
    assert project.context.max_ticket_lines == 2500
    assert project.gates.timeouts.model_dump() == {"install": 600, "lint": 300, "test": 900}
    assert project.run.integration == "local"


def test_example_from_task_md_is_valid(projects_dir: Path, git_repo: Path) -> None:
    write_project(
        projects_dir,
        f"""\
name: demo
repo: {json.dumps(str(git_repo))}
default_branch: main
template:
  name: fastapi-react
  source: fastapi-react
  ref: 0.1.0
commands:
  install: just install
  lint: just lint
  test: just test
agents:
  default: claude-code-cli        # claude-code-cli (more backends come later)
  reviewer: claude-code-cli       # optional per-role override
  backends:
    claude-code-cli:
      base_url: http://localhost:11434
      model: qwen3-coder
  budget_per_ticket:
    usd: 5                        # API backends
    tokens: 2000000               # subscription backends
limits:
  gate_retries: 3
  review_retries: 2
merge_policy:
  max_diff_lines: 400
  protected_paths: ["**/migrations/**", ".github/**", "**/auth/**"]
git:
  remote: https://github.com/ATOM43/spoolhq   # optional
tracker:
  kind: clickup                               # optional
  list_id: "901"
""",
    )
    project = load_project("demo", projects_dir=projects_dir)
    assert project.agents.backend_for("reviewer") == "claude-code-cli"
    backend = project.agents.backends["claude-code-cli"]
    assert (backend.base_url, backend.model) == ("http://localhost:11434", "qwen3-coder")
    assert project.agents.budget_per_ticket is not None
    assert project.agents.budget_per_ticket.tokens == 2_000_000
    assert project.template is not None
    assert (project.template.name, project.template.ref) == ("fastapi-react", "0.1.0")


def test_repo_with_tilde_is_expanded(
    projects_dir: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(git_repo.parent))
    monkeypatch.setenv("USERPROFILE", str(git_repo.parent))
    data = valid_data(git_repo)
    data["repo"] = f"~/{git_repo.name}"
    write_project(projects_dir, data)
    project = load_project("demo", projects_dir=projects_dir)
    assert project.repo == "~/repo"
    assert project.repo_path == git_repo


def test_stack_commands_are_optional(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    del data["commands"]
    write_project(projects_dir, data)
    project = load_project("demo", projects_dir=projects_dir)
    assert project.commands.model_dump(exclude_none=True) == {}
    assert project.commands.for_implementer() == {}


def test_new_commands_and_smoke_settings(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["commands"] = {"test": "just test", "format": "just fmt", "smoke": "just smoke"}
    data["commands"]["start"] = "just start"
    data["gates"] = {"smoke": {"enabled": False, "timeout_s": 60}}
    write_project(projects_dir, data)
    project = load_project("demo", projects_dir=projects_dir)
    # start never exits, so the implementer isn't offered it.
    assert project.commands.for_implementer() == {
        "test": "just test",
        "format": "just fmt",
        "smoke": "just smoke",
    }
    # No network in the sandbox: the app can't listen there, so smoke is left out (T98).
    assert project.commands.for_implementer(network=False) == {
        "test": "just test",
        "format": "just fmt",
    }
    assert project.gates.smoke.enabled is False
    assert project.gates.command_timeouts()["smoke"] == 60


def test_smoke_settings_default_on_with_300_s() -> None:
    gates = GatesSettings()
    assert (gates.smoke.enabled, gates.smoke.timeout_s) == (True, 300)


def test_a_workspace_can_be_written_before_its_repo(projects_dir: Path, tmp_path: Path) -> None:
    repo = tmp_path / "not-yet"
    result = init_project("demo", repo, projects_dir=projects_dir, commands={}, check_repo=False)
    data = parse((result.path / "project.yaml").read_text(encoding="utf-8"))
    assert "commands" not in data
    assert data["repo"] == str(repo.resolve())


@pytest.mark.parametrize("field", ["name", "repo", "tracker.list_id"])
def test_missing_required_field_is_named(projects_dir: Path, git_repo: Path, field: str) -> None:
    data = valid_data(git_repo)
    del_path(data, field)
    assert errors_for(projects_dir, data) == [f"project.yaml: {field}: field required"]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("git.remote", "https://gitlab.com/owner/repo", "not a GitHub URL"),
        ("git.remote", "http://github.com/owner/repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner/repo/tree/main", "not a GitHub URL"),
        ("git.remote", "https://github.com.evil.example/owner/repo", "not a GitHub URL"),
        ("git.remote", "git@github.com:owner/repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner/..", "not a GitHub URL"),
        ("git.remote", "https://github.com/-owner/repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/.owner/repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/own_er/repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/own.er/repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/" + "o" * 40 + "/repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner/-repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner/.repo", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner/re po", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner/re~po", "not a GitHub URL"),
        ("git.remote", "https://github.com/owner/" + "r" * 101, "not a GitHub URL"),
        ("git.remote", "git@github.com:-owner/repo.git", "not a GitHub URL"),
        ("git.remote", "git@github.com:owner/.repo.git", "not a GitHub URL"),
        ("agents.default", "copilot", "unknown backend 'copilot'; " + KNOWN_BACKENDS),
        ("agents.reviewer", "gemini-cli", "unknown backend 'gemini-cli'; " + KNOWN_BACKENDS),
        (
            "agents.backends.claude-code-cli.base_url",
            "http://example.com",
            "'http://example.com': plain http is allowed only for localhost; use https",
        ),
        (
            "agents.backends.claude-code-cli.base_url",
            "https://user:pw@api.example.com",
            "must not contain a username or password",
        ),
        (
            "agents.backends.claude-code-cli.base_url",
            "http://user@localhost:11434",
            "must not contain a username or password",
        ),
        (
            "agents.backends.claude-code-cli.base_url",
            "ftp://localhost",
            "'ftp://localhost' must be an http or https URL",
        ),
        (
            "agents.backends.claude-code-cli.base_url",
            "http://localhost:99999",
            "'http://localhost:99999' is not a valid URL",
        ),
        ("agents.backends.claude-code-cli.model", " ", BAD_MODEL),
        ("agents.planner.model", "-rf", BAD_MODEL),
        ("agents.implementer.model", "a b", BAD_MODEL),
        ("agents.reviewer.model", "x" * 101, BAD_MODEL),
        ("agents.budget_per_ticket.usd", -1, "must be greater than 0"),
        ("agents.budget_per_ticket.tokens", 0, "must be greater than 0"),
        ("limits.gate_retries", 11, "must be at most 10"),
        ("limits.review_retries", -1, "must be at least 0"),
        ("limits.max_reviews", 0, "must be at least 1"),
        ("limits.max_reviews", 11, "must be at most 10"),
        ("limits.max_resolutions", 4, "must be at most 3"),
        ("merge_policy.max_diff_lines", 5, "must be at least 10"),
        ("merge_policy.max_diff_lines", 100_001, "must be at most 100000"),
        ("commands.test", "  ", "must not be empty"),
        ("tracker.kind", "jira", "must be one of 'clickup'"),
        ("tracker.status_map.done", " ", "must not be empty"),
        ("tracker.status_map.merged", "closed", "unknown key"),
        (
            "tracker.comment_on_runs",
            "sometimes",
            "input should be a valid boolean, unable to interpret input",
        ),
        ("run.integration", "github", "must be one of 'local' or 'hold'"),
        ("run.budget_tokens", 0, "must be at least 1"),
        ("run.budget_minutes", 0, "must be at least 1"),
        ("context.max_chars", 10000, "must be at least 20000"),
        ("context.max_chars", 2_000_001, "must be at most 2000000"),
        ("context.progress_entries", 0, "must be at least 1"),
        ("context.decisions_lines", 10_001, "must be at most 10000"),
        ("context.max_ticket_lines", 199, "must be at least 200"),
        ("context.max_ticket_lines", 5001, "must be at most 5000"),
        (
            "context.max_ticket_lines",
            12.5,
            "input should be a valid integer, got a number with a fractional part",
        ),
        ("gates.timeouts.test", 5, "must be at least 10"),
        ("gates.timeouts.install", 7_201, "must be at most 7200"),
        ("commands.test", "just test && rm -rf /", SHELL_SYNTAX),
        ("commands.test", "just test | tee x", SHELL_SYNTAX),
        ("commands.lint", "echo `id`", SHELL_SYNTAX),
        ("commands.format", "just fmt; rm -rf /", SHELL_SYNTAX),
        ("commands.smoke", "just smoke | tee x", SHELL_SYNTAX),
        ("commands.start", " ", "must not be empty"),
        (
            "gates.smoke.enabled",
            "sometimes",
            "input should be a valid boolean, unable to interpret input",
        ),
        ("gates.smoke.timeout_s", 0, "must be at least 1"),
        ("gates.smoke.timeout_s", 7_201, "must be at most 7200"),
        (
            "commands.install",
            'pip install "x',
            "can't be split into arguments: No closing quotation",
        ),
        ("limits.gate_retires", 3, "unknown key (did you mean 'gate_retries'?)"),
        ("colour", "blue", "unknown key"),
    ],
)
def test_wrong_value_gives_documented_message(
    projects_dir: Path, git_repo: Path, field: str, value: Any, message: str
) -> None:
    data = valid_data(git_repo)
    set_path(data, field, value)
    assert errors_for(projects_dir, data) == [f"project.yaml: {field}: {message}"]


def test_an_unknown_unattended_allow_rule_names_the_field_and_the_valid_set(
    projects_dir: Path, git_repo: Path
) -> None:
    data = valid_data(git_repo)
    set_path(data, "run.unattended_allow", ["needs_human", "everything"])
    rules = (
        "'protected_paths', 'new_dependencies', 'needs_human', 'unanchored_criteria', "
        "'resolver_touched' or 'unverified_items'"
    )
    assert errors_for(projects_dir, data) == [
        f"project.yaml: run.unattended_allow[1]: must be one of {rules}"
    ]


@pytest.mark.parametrize("gate", ["secret_scan", "test_guard", "repo_safety"])
def test_a_gate_in_unattended_allow_is_refused_as_a_change_to_the_gate(
    projects_dir: Path, git_repo: Path, gate: str
) -> None:
    data = valid_data(git_repo)
    set_path(data, "run.unattended_allow", ["needs_human", gate])
    assert errors_for(projects_dir, data) == [
        f"project.yaml: run.unattended_allow: {gate} block in every mode and cannot be "
        "listed here; waiving a gate is a change to the gate, not a run setting"
    ]


@pytest.mark.parametrize(
    "remote",
    [
        "https://github.com/ATOM43/spoolhq",
        "https://github.com/ATOM43/spoolhq.git",
        "git@github.com:ATOM43/spoolhq.git",
        "https://github.com/some-org/my.repo_name",
        "https://github.com/a/b",
        "https://github.com/Owner-1/_private-repo.v2",
        "https://github.com/" + "o" * 39 + "/" + "r" * 100,
        "git@github.com:" + "o" * 39 + "/" + "r" * 100 + ".git",
    ],
)
def test_github_remotes_are_accepted(projects_dir: Path, git_repo: Path, remote: str) -> None:
    data = valid_data(git_repo)
    set_path(data, "git.remote", remote)
    write_project(projects_dir, data)
    assert load_project("demo", projects_dir=projects_dir).git.remote == remote


def test_registered_backends_are_accepted(
    projects_dir: Path, git_repo: Path, fake_backend: FakeBackend
) -> None:
    fake = fake_backend("fake-a", FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl"))
    data = valid_data(git_repo)
    data["agents"] = {"default": "claude-code-cli", "planner": "fake-a"}
    write_project(projects_dir, data)
    agents = load_project("demo", projects_dir=projects_dir).agents
    assert agents.backend_for("planner") == "fake-a"
    assert agents.runner_for("planner") is fake
    assert agents.backend_for("implementer") == agents.backend_for("reviewer") == "claude-code-cli"


def test_unknown_backend_in_backends_names_the_field(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["agents"] = {"backends": {"gemini-cli": {"model": "x"}}}
    [error] = errors_for(projects_dir, data)
    assert error.startswith("project.yaml: agents.backends")
    assert "unknown backend 'gemini-cli'" in error


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434",
        "http://127.0.0.1:8080/v1",
        "http://[::1]:11434",
        "https://api.example.com",
    ],
)
def test_good_base_urls_are_accepted(projects_dir: Path, git_repo: Path, url: str) -> None:
    data = valid_data(git_repo)
    data["agents"] = {"backends": {"claude-code-cli": {"base_url": url}}}
    write_project(projects_dir, data)
    agents = load_project("demo", projects_dir=projects_dir).agents
    assert agents.backends["claude-code-cli"].base_url == url


@pytest.mark.parametrize("name", ["../x", "Demo", "-demo", "demo_1", "a" * 64, "", "demo/x"])
def test_bad_slug_is_refused(projects_dir: Path, git_repo: Path, name: str) -> None:
    data = valid_data(git_repo)
    data["name"] = name
    rule = "must be 1-63 lowercase letters, digits or hyphens, starting with a letter or digit"
    assert f"project.yaml: name: {rule}" in errors_for(projects_dir, data)


def test_name_must_match_folder(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["name"] = "other"
    assert errors_for(projects_dir, data) == [
        "project.yaml: name: 'other' does not match the project folder name 'demo'"
    ]


@pytest.mark.parametrize("revision", ["main~1", "main^", "main@{0}"])
def test_default_branch_must_be_a_branch_name(
    projects_dir: Path, git_repo: Path, revision: str
) -> None:
    data = valid_data(git_repo)
    data["default_branch"] = revision
    assert errors_for(projects_dir, data) == [
        f"project.yaml: default_branch: {revision!r} is not a valid branch name"
    ]


def test_default_branch_main_is_accepted(projects_dir: Path, git_repo: Path) -> None:
    write_project(projects_dir, valid_data(git_repo))
    assert load_project("demo", projects_dir=projects_dir).default_branch == "main"


def test_default_branch_git_error_is_reported(projects_dir: Path, git_repo: Path) -> None:
    # A corrupt packed-refs file makes git fail, which must not read as "not found".
    (git_repo / ".git" / "packed-refs").write_text("not a ref line\n", encoding="utf-8")
    data = valid_data(git_repo)
    data["default_branch"] = "release"
    [error] = errors_for(projects_dir, data)
    assert error.startswith("project.yaml: default_branch: git show-ref failed (exit 128): ")
    assert "packed-refs" in error


def test_all_errors_are_reported_at_once(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["limits"] = {"gate_retries": 99}
    data["git"] = {"remote": "nope"}
    assert errors_for(projects_dir, data) == [
        "project.yaml: limits.gate_retries: must be at most 10",
        "project.yaml: git.remote: not a GitHub URL",
    ]


def test_list_items_use_index_paths(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["merge_policy"] = {"protected_paths": ["docs/**", ""]}
    assert errors_for(projects_dir, data) == [
        "project.yaml: merge_policy.protected_paths[1]: must not be empty"
    ]


def test_protected_paths_replace_the_default_and_extra_adds(
    projects_dir: Path, git_repo: Path
) -> None:
    data = valid_data(git_repo)
    data["merge_policy"] = {"protected_paths": ["docs/**"]}
    write_project(projects_dir, data)
    assert load_project("demo", projects_dir=projects_dir).merge_policy.protected() == ["docs/**"]
    data["merge_policy"] = {"protected_paths_extra": ["infra/**"]}
    write_project(projects_dir, data)
    protected = load_project("demo", projects_dir=projects_dir).merge_policy.protected()
    assert protected == [*DEFAULT_PROTECTED_PATHS, "infra/**"]


def test_bad_protected_path_patterns_are_refused(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["merge_policy"] = {
        "protected_paths": ["/etc/x", "../x"],
        "protected_paths_extra": ["", "C:/x", "a/../b"],
    }
    assert errors_for(projects_dir, data) == [
        "project.yaml: merge_policy.protected_paths[0]: must be a repo-relative pattern, "
        "got '/etc/x'",
        "project.yaml: merge_policy.protected_paths[1]: must not contain '..', got '../x'",
        "project.yaml: merge_policy.protected_paths_extra[0]: must not be empty",
        "project.yaml: merge_policy.protected_paths_extra[1]: must be a repo-relative pattern, "
        "got 'C:/x'",
        "project.yaml: merge_policy.protected_paths_extra[2]: must not contain '..', got 'a/../b'",
    ]


@pytest.mark.parametrize(
    ("repo", "message"),
    [
        ("missing", "path does not exist"),
        ("plain", "not a git work tree"),
        ("relative", "must be an absolute path (or start with ~)"),
    ],
)
def test_bad_repo_in_yaml(
    projects_dir: Path, git_repo: Path, tmp_path: Path, repo: str, message: str
) -> None:
    (tmp_path / "plain").mkdir()
    data = valid_data(git_repo)
    data["repo"] = "some/relative/path" if repo == "relative" else str(tmp_path / repo)
    [error] = errors_for(projects_dir, data)
    assert error.startswith(f"project.yaml: repo: {message}")


def test_missing_branch_in_yaml(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["default_branch"] = "develop"
    assert errors_for(projects_dir, data) == [
        f"project.yaml: default_branch: branch 'develop' not found in {git_repo}"
    ]


@pytest.mark.parametrize(
    ("text", "location"),
    [
        ("name: demo\ncommands: [a,\n", "line 3, column 1"),
        ("name: demo\n  repo: x\n", "line 2, column 7"),
        ("name: demo\nname: again\n", "line 2, column 1"),
    ],
)
def test_yaml_syntax_error_has_line_and_column(
    projects_dir: Path, text: str, location: str
) -> None:
    write_project(projects_dir, text)
    with pytest.raises(ProjectError) as excinfo:
        load_project("demo", projects_dir=projects_dir)
    assert not isinstance(excinfo.value, ProjectValidationError)
    assert str(excinfo.value).startswith(f"project.yaml: {location}: ")


def test_python_tags_are_not_constructed(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    del data["name"]
    text = json.dumps(data)[:-1] + ', "name": !!python/object/apply:os.getcwd []}'
    errors = errors_for(projects_dir, text)
    assert errors == ["project.yaml: name: input should be a valid string"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "project.yaml: the file is empty"),
        ("- a\n", "project.yaml: expected a mapping of settings"),
    ],
)
def test_empty_or_non_mapping_file(projects_dir: Path, text: str, message: str) -> None:
    assert errors_for(projects_dir, text) == [message]


def test_load_refuses_path_tricks(projects_dir: Path) -> None:
    with pytest.raises(ProjectError, match="invalid project name '../x'"):
        load_project("../x", projects_dir=projects_dir)


def test_load_missing_project(projects_dir: Path) -> None:
    with pytest.raises(ProjectError, match="no project 'nope'"):
        load_project("nope", projects_dir=projects_dir)


def test_load_missing_yaml(projects_dir: Path) -> None:
    (projects_dir / "demo").mkdir(parents=True)
    with pytest.raises(ProjectError, match="project.yaml: not found"):
        load_project("demo", projects_dir=projects_dir)


COMMENTED_YAML = """\
# My project. Keep this comment.
name: demo
repo: {repo}
commands:
  install: just install
  lint: just lint   # runs ruff and eslint
  test: just test
limits:
  gate_retries: 3   # be patient
  review_retries: 2
merge_policy:
  protected_paths: ['**/migrations/**', docs/**]
"""


def test_round_trip_keeps_file_unchanged(projects_dir: Path, git_repo: Path) -> None:
    text = COMMENTED_YAML.format(repo=json.dumps(str(git_repo)))
    path = write_project(projects_dir, text)
    save_project(load_project("demo", projects_dir=projects_dir), projects_dir=projects_dir)
    assert path.read_text(encoding="utf-8") == text


def test_an_allowed_resolver_rule_round_trips_byte_identically(
    projects_dir: Path, git_repo: Path
) -> None:
    text = COMMENTED_YAML.format(repo=json.dumps(str(git_repo)))
    text += "run:\n  unattended: true\n  unattended_allow: [resolver_touched]  # finish alone\n"
    path = write_project(projects_dir, text)
    project = load_project("demo", projects_dir=projects_dir)
    assert project.run.unattended_allow == ["resolver_touched"]
    save_project(project, projects_dir=projects_dir)
    assert path.read_bytes() == text.encode()


def test_round_trip_change_keeps_comments(projects_dir: Path, git_repo: Path) -> None:
    path = write_project(projects_dir, COMMENTED_YAML.format(repo=json.dumps(str(git_repo))))
    project = load_project("demo", projects_dir=projects_dir)
    limits = project.limits.model_copy(update={"gate_retries": 5})
    save_project(project.model_copy(update={"limits": limits}), projects_dir=projects_dir)

    saved = path.read_text(encoding="utf-8")
    assert "# My project. Keep this comment." in saved
    assert "lint: just lint   # runs ruff and eslint" in saved
    assert "gate_retries: 5" in saved
    assert "# be patient" in saved
    assert "agents" not in saved  # settings the user left out stay out
    assert load_project("demo", projects_dir=projects_dir).limits.gate_retries == 5


def test_save_refuses_invalid_values(projects_dir: Path, git_repo: Path) -> None:
    path = write_project(projects_dir, valid_data(git_repo))
    before = path.read_text(encoding="utf-8")
    project = load_project("demo", projects_dir=projects_dir)
    bad = project.model_copy(
        update={"limits": project.limits.model_copy(update={"gate_retries": 99})}
    )
    with pytest.raises(ProjectValidationError, match="limits.gate_retries: must be at most 10"):
        save_project(bad, projects_dir=projects_dir)
    assert path.read_text(encoding="utf-8") == before


def test_init_creates_workspace(projects_dir: Path, git_repo: Path) -> None:
    result = init_project("demo", git_repo, projects_dir=projects_dir, remote=None)
    folder = projects_dir / "demo"
    assert result.path == folder
    assert sorted(p.name for p in folder.iterdir()) == [
        "CONTEXT.md",
        "project.yaml",
        "runs",
        "tickets",
    ]
    context = (folder / "CONTEXT.md").read_text(encoding="utf-8")
    for heading in ("## Objective", "## Background", "## Requirements", "## Deliverables"):
        assert heading in context
    yaml_text = (folder / "project.yaml").read_text(encoding="utf-8")
    assert "check that these install, lint and test your repo" in yaml_text
    assert "install: just install" in yaml_text
    assert result.missing_notes == ["PROGRESS.md", "DECISIONS.md", "CLAUDE.md"]
    project = load_project("demo", projects_dir=projects_dir)
    assert project == result.project
    assert project.repo_path == git_repo.resolve()


def test_init_with_template_settings(projects_dir: Path, git_repo: Path) -> None:
    commands = {"install": "make deps", "lint": "make lint", "test": "make check"}
    result = init_project(
        "demo",
        git_repo,
        projects_dir=projects_dir,
        commands=commands,
        template={"name": "t", "source": "/srv/t", "ref": None},
        template_description="Made from t.",
    )
    assert result.project.commands.model_dump(exclude_none=True) == commands
    assert result.project.template is not None
    assert result.project.template.model_dump() == {"name": "t", "source": "/srv/t", "ref": None}
    text = (projects_dir / "demo" / "project.yaml").read_text(encoding="utf-8")
    assert "template:\n  name: t\n  source: /srv/t\n" in text
    assert "ref:" not in text
    assert "From the template's spoolhq-template.yaml." in text
    assert template_description("demo", projects_dir=projects_dir) == "Made from t."
    assert load_project("demo", projects_dir=projects_dir) == result.project


def test_template_description_is_none_without_a_template(
    projects_dir: Path, git_repo: Path
) -> None:
    init_project("demo", git_repo, projects_dir=projects_dir)
    assert template_description("demo", projects_dir=projects_dir) is None


def test_an_unreadable_template_description(projects_dir: Path, git_repo: Path) -> None:
    init_project("demo", git_repo, projects_dir=projects_dir)
    (projects_dir / "demo" / "TEMPLATE.md").write_bytes(b"\xff\xfe bad")
    with pytest.raises(ProjectError, match="cannot read .*TEMPLATE.md"):
        template_description("demo", projects_dir=projects_dir)


def test_a_template_must_be_a_block(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["template"] = "fastapi-react"
    write_project(projects_dir, json.dumps(data))
    with pytest.raises(ProjectValidationError) as info:
        load_project("demo", projects_dir=projects_dir)
    assert info.value.errors == [
        "project.yaml: template: input should be a valid dictionary or instance of TemplateInfo"
    ]


def test_init_finds_repo_notes(projects_dir: Path, git_repo: Path) -> None:
    for note in ("PROGRESS.md", "DECISIONS.md", "CLAUDE.md"):
        (git_repo / note).write_text("notes\n", encoding="utf-8")
    result = init_project("demo", git_repo, projects_dir=projects_dir)
    assert result.missing_notes == []


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("missing", "repo: path does not exist"),
        ("plain", "repo: not a git work tree"),
        ("branch", "default_branch: branch 'develop' not found"),
        ("remote", "git.remote: not a GitHub URL"),
        ("name", "name: must be 1-63 lowercase"),
    ],
)
def test_init_refuses_bad_input_and_creates_nothing(
    projects_dir: Path, git_repo: Path, tmp_path: Path, case: str, message: str
) -> None:
    (tmp_path / "plain").mkdir()
    repo = {"missing": tmp_path / "missing", "plain": tmp_path / "plain"}.get(case, git_repo)
    with pytest.raises(ProjectValidationError) as excinfo:
        init_project(
            "../x" if case == "name" else "demo",
            repo,
            projects_dir=projects_dir,
            branch="develop" if case == "branch" else "main",
            remote="https://gitlab.com/a/b" if case == "remote" else None,
        )
    assert any(error.startswith(message) for error in excinfo.value.errors), excinfo.value.errors
    assert not projects_dir.exists()


def test_init_refuses_existing_folder(projects_dir: Path, git_repo: Path) -> None:
    existing = projects_dir / "demo"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ProjectError, match="project folder already exists"):
        init_project("demo", git_repo, projects_dir=projects_dir)
    assert [p.name for p in existing.iterdir()] == ["keep.txt"]
    assert [p.name for p in projects_dir.iterdir()] == ["demo"]


def _fail_after_yaml(folder: Path, project: Project, description: str | None) -> None:
    (folder / "project.yaml").write_text("partial", encoding="utf-8")
    raise OSError("disk full")


def test_failure_mid_init_leaves_nothing(
    projects_dir: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workspace_module, "_populate", _fail_after_yaml)
    with pytest.raises(OSError, match="disk full"):
        init_project("demo", git_repo, projects_dir=projects_dir)
    assert list(projects_dir.iterdir()) == []


def test_failed_rename_leaves_nothing(
    projects_dir: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Path, target: Path) -> Path:
        raise OSError("rename failed")

    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.raises(OSError, match="rename failed"):
        init_project("demo", git_repo, projects_dir=projects_dir)
    assert list(projects_dir.iterdir()) == []


def _repo_paths(repo: Path) -> list[Path]:
    """Every path under ``repo`` except the lock of git's detached auto-maintenance, which
    comes and goes after any commit on its own schedule."""
    return sorted(p.relative_to(repo) for p in repo.rglob("*") if p.name != "maintenance.lock")


def test_init_never_modifies_the_repo(projects_dir: Path, git_repo: Path) -> None:
    before = _repo_paths(git_repo)
    init_project("demo", git_repo, projects_dir=projects_dir)
    assert _repo_paths(git_repo) == before


def test_repo_paths_ignore_git_maintenance_lock(git_repo: Path) -> None:
    before = _repo_paths(git_repo)
    (git_repo / ".git" / "objects" / "maintenance.lock").write_text("", encoding="utf-8")
    assert _repo_paths(git_repo) == before


def test_missing_git_is_reported(
    projects_dir: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("spoolhq.services.git.runner._git_path", None)
    patch_module(monkeypatch, git_runner, "shutil", which=lambda name: None)
    with pytest.raises(ProjectValidationError) as excinfo:
        init_project("demo", git_repo, projects_dir=projects_dir)
    assert excinfo.value.errors == ["repo: git not found on PATH"]
    assert not projects_dir.exists()


def test_has_spec_ignores_a_blank_or_untouched_starter(workspace: Path, projects_dir: Path) -> None:
    assert not has_spec("demo", projects_dir=projects_dir)  # init's starter outline
    spec = workspace / "CONTEXT.md"
    spec.write_text("  \n", encoding="utf-8")
    assert not has_spec("demo", projects_dir=projects_dir)
    spec.write_text("# Objective\nShip it.\n", encoding="utf-8")
    assert has_spec("demo", projects_dir=projects_dir)
    spec.unlink()
    assert not has_spec("demo", projects_dir=projects_dir)


def test_decision_areas_default_and_custom(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    write_project(projects_dir, data)
    notes = load_project("demo", projects_dir=projects_dir).notes
    assert notes.decision_areas == ["general", "api", "data", "ui", "infra", "testing"]
    data["notes"] = {"decision_areas": ["backend", "web-ui"]}
    write_project(projects_dir, data)
    assert load_project("demo", projects_dir=projects_dir).notes.decision_areas == [
        "backend",
        "web-ui",
    ]


def test_bad_decision_areas_are_refused(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    data["notes"] = {"decision_areas": ["api", "../x"]}
    assert errors_for(projects_dir, data)[0].startswith("project.yaml: notes.decision_areas[1]: ")
    data["notes"] = {"decision_areas": ["api", "api"]}
    assert errors_for(projects_dir, data) == [
        "project.yaml: notes.decision_areas: decision areas must be unique"
    ]
    data["notes"] = {"decision_areas": []}
    assert errors_for(projects_dir, data)[0].startswith("project.yaml: notes.decision_areas: ")


def test_file_size_gate_settings(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    write_project(projects_dir, data)
    gates = load_project("demo", projects_dir=projects_dir).gates
    assert gates.max_file_lines == 500
    assert gates.max_file_lines_exempt == ["**/*.lock", "**/*-lock.*", "**/*.min.*"]
    data["gates"] = {"max_file_lines": 0, "max_file_lines_exempt": ["gen/**"]}
    write_project(projects_dir, data)
    gates = load_project("demo", projects_dir=projects_dir).gates
    assert (gates.max_file_lines, gates.max_file_lines_exempt) == (0, ["gen/**"])
    data["gates"] = {"max_file_lines": -1}
    assert errors_for(projects_dir, data)[0].startswith("project.yaml: gates.max_file_lines: ")
    data["gates"] = {"max_file_lines_exempt": ["../x"]}
    assert errors_for(projects_dir, data)[0].startswith(
        "project.yaml: gates.max_file_lines_exempt[0]: "
    )


def test_the_coverage_settings_are_bounded(projects_dir: Path, git_repo: Path) -> None:
    data = valid_data(git_repo)
    write_project(projects_dir, data)
    gates = load_project("demo", projects_dir=projects_dir).gates
    assert (gates.coverage_tolerance, gates.coverage_floor) == (1.0, 0)
    data["gates"] = {"coverage_tolerance": 0, "coverage_floor": 85}
    write_project(projects_dir, data)
    gates = load_project("demo", projects_dir=projects_dir).gates
    assert (gates.coverage_tolerance, gates.coverage_floor) == (0, 85)
    for key in ("coverage_tolerance", "coverage_floor"):
        for bad in (-0.1, 100.1, "nan"):
            data["gates"] = {key: bad}
            assert errors_for(projects_dir, data)[0].startswith(f"project.yaml: gates.{key}: ")
    assert gates.coverage_window == 3
    for wrong in (0, 1.5, 1001):
        data["gates"] = {"coverage_window": wrong}
        assert errors_for(projects_dir, data)[0].startswith("project.yaml: gates.coverage_window: ")
