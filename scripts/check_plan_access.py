"""Fail when daemon code opens a project's plan by a path of its own.

A project has two places: the run data on this machine and the plan, which may live
somewhere else (docs/architecture.md, "Projects"). Code asks `services/projects` for one of
them: `run_data_dir`, or `open_plan` / `plan_in`. Ticket files belong to `services/tickets`.

Flags, outside `services/projects` and `services/moving`: `project_dir`, a path joined onto
the projects folder, and a path that ends in `project.yaml`, `CONTEXT.md`, `tickets` or `features`,
written out or through a constant. Outside `services/tickets` too: the functions that give a ticket
file's path. Run by `just lint`. Standard library only, so it runs before any dependency is
installed.
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "daemon/src/spoolhq"
PROJECTS = f"{SOURCE}/services/projects/"
TICKETS = f"{SOURCE}/services/tickets/"
MOVING = f"{SOURCE}/services/moving/"  # copies a plan from one place to the other
PLAN_FILES = frozenset({"project.yaml", "CONTEXT.md", "tickets", "features"})
# Constants of services/projects that name a plan file.
CONSTANTS = {"CONTEXT_FILE": "CONTEXT.md", "TICKETS_DIR": "tickets", "FEATURES_DIR": "features"}
TICKET_PATHS = frozenset({"tickets_dir", "find_ticket_file", "read_ticket", "TICKETS_DIR"})


def _constants(tree: ast.Module) -> dict[str, str]:
    """Name -> text of the constants the file sets or imports from `services/projects`."""
    found = dict(CONSTANTS)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = str(node.value.value)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
            "spoolhq.services.projects"
        ):
            for alias in node.names:
                if alias.name == "FILE_NAME":
                    found[alias.asname or alias.name] = "project.yaml"
    return found


def _names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.ImportFrom):
        return [alias.name for alias in node.names]
    return []


def _joined(node: ast.AST, constants: dict[str, str]) -> str | None:
    """What is wrong with a path that `/` or `joinpath` puts together."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, parts = node.left, [node.right]
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "joinpath"
    ):
        left, parts = node.func.value, node.args
    else:
        return None
    if _names(left) in (["projects_dir"], ["_projects_dir"]):
        return "joins a path onto the projects folder"
    for part in parts:
        text = part.value if isinstance(part, ast.Constant) else None
        if isinstance(part, ast.Name):
            text = constants.get(part.id)
        if isinstance(text, str) and text.split("/")[0] in PLAN_FILES:
            return f"opens the plan's {text} by its path"
    return None


def violations(root: Path = ROOT) -> list[str]:
    found = []
    for path in sorted((root / SOURCE).rglob("*.py")):
        name = path.relative_to(root).as_posix()
        if name.startswith((PROJECTS, MOVING)):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        constants = _constants(tree)
        for node in ast.walk(tree):
            problems = [f"uses {n}" for n in _names(node) if n == "project_dir"]
            if not name.startswith(TICKETS):
                problems += [f"uses {n}" for n in _names(node) if n in TICKET_PATHS]
                if joined := _joined(node, constants):
                    problems.append(joined)
            found += [
                f"{name}:{getattr(node, 'lineno', 0)}: {problem}"
                for problem in dict.fromkeys(problems)
            ]
    return found


def main() -> int:
    found = violations()
    for line in found:
        print(f"{line}; ask for run_data_dir, open_plan or services/tickets", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
