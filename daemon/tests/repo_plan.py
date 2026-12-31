"""A project whose plan is in its repository, for tests: ``.spoolhq/`` in commits of ``main``."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from spoolhq.services.projects import Plan, confirm, init_project, open_plan, unconfirmed
from spoolhq.services.projects.model import LOCAL_KEYS, SHARED_KEYS
from spoolhq.services.projects.two_files import without
from spoolhq.services.projects.yaml_io import parse, to_plain
from tests.conftest import run_git, set_identity

LINK, SUBMODULE = "120000", "160000"
SPEC = "# Greetings\n\nSay hello.\n"


def commit_plan(repo: Path, files: Mapping[str, str | bytes | None], message: str = "plan") -> str:
    """Commit ``.spoolhq/<path>`` with exactly these bytes (None deletes it); the new commit."""
    for name, content in files.items():
        path = repo / ".spoolhq" / name
        if content is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    run_git(repo, "-c", "core.autocrlf=false", "add", "--all", "--", ".spoolhq")
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", message)
    return run_git(repo, "rev-parse", "HEAD").strip()


def commit_special(repo: Path, path: str, mode: str, target: str) -> None:
    """Commit a link to ``target`` or a submodule at ``path``, without making one on disk, so
    it works where links need extra rights."""
    if mode == LINK:
        source = repo.parent / "link-target"
        source.write_text(target, encoding="utf-8", newline="\n")
        sha = run_git(repo, "hash-object", "-w", "--no-filters", str(source)).strip()
    else:
        sha = run_git(repo, "rev-parse", "HEAD").strip()
    run_git(repo, "rm", "-r", "--quiet", "--cached", "--ignore-unmatch", "--", path)
    # Git for Windows refuses a name that Windows can't have, like one with a line break.
    any_name = ("-c", "core.protectNTFS=false")
    run_git(repo, *any_name, "update-index", "--add", "--cacheinfo", f"{mode},{sha},{path}")
    run_git(repo, "commit", "--quiet", "--no-verify", "-m", "special")


def local_settings(repo: Path, *, name: str = "demo", **more: Any) -> dict[str, Any]:
    """The workspace's ``project.yaml`` of such a project."""
    return {"name": name, "repo": str(repo), "plan": "repository", **more}


def write_local(workspace: Path, settings: Mapping[str, Any]) -> None:
    # JSON is valid YAML.
    text = json.dumps(settings, indent=2)
    (workspace / "project.yaml").write_text(text, encoding="utf-8", newline="\n")


def open_plan_now(projects_dir: Path, name: str = "demo") -> Plan:
    return open_plan(name, projects_dir=projects_dir)


def confirm_now(projects_dir: Path, name: str = "demo") -> None:
    """The user confirms what the repository says now."""
    plan = open_plan(name, projects_dir=projects_dir)
    if (found := unconfirmed(name, plan)) is not None:
        confirm(name, plan, found.hash)


def make_repo_project(
    repo: Path, projects_dir: Path, files: Mapping[str, str | bytes], name: str = "demo"
) -> Path:
    """The workspace of ``name``, whose plan is ``files`` in the repository. The spec that
    ``init`` wrote stays in the workspace: it must not count."""
    set_identity(repo)
    workspace = init_project(name, repo, projects_dir=projects_dir).path
    write_local(workspace, local_settings(repo, name=name))
    commit_plan(repo, files)
    return workspace


def ticket_text(ticket_id: str, *, extra: str = "", depends: str = "") -> str:
    """An approved ticket's file: no status, no tracker reference."""
    return (
        f"---\nid: {ticket_id}\ntitle: Greet {ticket_id}\nphase: 2\ndepends_on: [{depends}]\n"
        f"estimate_h: 1\n{extra}---\n\nSay hello.\n\n## Done when\n\n- [ ] It says hello\n"
    )


def snapshot(*folders: Path) -> dict[str, bytes]:
    """Every file below ``folders`` but the run log, the lock and what git keeps for itself."""
    skipped = ("state.db", "tickets.lock")
    return {
        str(path): path.read_bytes()
        for folder in folders
        for path in sorted(folder.rglob("*"))
        if path.is_file() and ".git" not in path.parts and not path.name.startswith(skipped)
    }


def move_into_repo(workspace: Path, repo: Path) -> None:
    """Give a project with its plan on the machine the same plan in the repository: ready
    tickets become approved ones, drafts stay."""
    data = to_plain(parse((workspace / "project.yaml").read_text(encoding="utf-8")))
    shared = without(data, LOCAL_KEYS)
    files: dict[str, str | bytes | None] = {"project.yaml": json.dumps(shared, indent=2) + "\n"}
    spec = workspace / "CONTEXT.md"
    files["CONTEXT.md"] = spec.read_bytes()
    spec.unlink()
    for path in sorted((workspace / "tickets").glob("*.md")):
        text = path.read_text(encoding="utf-8")  # with CRLF on Windows
        if "\nstatus: ready\n" in text:
            files[f"tickets/{path.name}"] = text.replace("\nstatus: ready\n", "\n")
            path.unlink()
    write_local(workspace, {**without(data, SHARED_KEYS), "plan": "repository"})
    commit_plan(repo, files)
    confirm_now(workspace.parent, workspace.name)
