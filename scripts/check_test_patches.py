"""Fail when a daemon test patches a standard-library module that every thread shares.

`monkeypatch.setattr(runner.time, "sleep", ...)` sets `time.sleep` for the whole xdist
worker, not just for `runner`: any other thread then sleeps, runs or looks up programs
the test's way, and the test sees their calls. Patch the name inside the module under
test instead, with `tests.conftest.patch_module` (decision 546).

Flags `setattr`/`delattr` (on any monkeypatch object) and `mock.patch` whose target is
a standard-library module: by name (`subprocess`), through a module that imported it
(`runner.subprocess`) or as a dotted string (`"sys.frozen"`). Run by `just lint`.
Standard library only, so it runs before any dependency is installed.
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = "daemon/tests"
SOURCE = "daemon/src"
STDLIB = frozenset(sys.stdlib_module_names)
PATCHERS = frozenset({"patch", "mock.patch", "unittest.mock.patch", "patch.object"})
# "module.attribute" -> why a test may replace it for the whole process.
ALLOWED: dict[str, str] = {
    "sys.stdout": "the process's own output, which pytest's capture replaces per test too",
    "sys.stderr": "the process's own output, which pytest's capture replaces per test too",
    "sys.argv": "read once by a CLI entry point; no thread decides anything from it",
}


def _ours(segments: list[str], root: Path) -> int:
    """How many leading segments of a dotted path name SpoolHQ's own packages."""
    count = 0
    while count < len(segments):
        path = root / SOURCE / Path(*segments[: count + 1])
        if not (path.is_dir() or path.with_suffix(".py").is_file()):
            break
        count += 1
    return count


def _stdlib_imports(tree: ast.Module) -> dict[str, str]:
    """Local name -> standard-library module, for `import x` and `import x as y`."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top in STDLIB:
                    names[alias.asname or top] = alias.name if alias.asname else top
    return names


def _target(call: ast.Call, imports: dict[str, str], root: Path) -> str | None:
    """`module.attribute` when the call patches a standard-library module, else None."""
    func = ast.unparse(call.func)
    if not (func.endswith(("setattr", "delattr")) or func in PATCHERS) or not call.args:
        return None
    first = call.args[0]
    second = call.args[1] if len(call.args) > 1 else None
    attr = second.value if isinstance(second, ast.Constant) else "?"
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        segments = first.value.split(".")
        rest = segments[_ours(segments, root) :]
        for module, name in zip(rest, rest[1:], strict=False):
            if module in STDLIB:
                return f"{module}.{name}"
        return None
    if isinstance(first, ast.Name) and first.id in imports:
        return f"{imports[first.id]}.{attr}"
    if isinstance(first, ast.Attribute) and first.attr in STDLIB:
        return f"{first.attr}.{attr}"
    return None


def violations(root: Path = ROOT) -> list[str]:
    found = []
    for path in sorted((root / TESTS).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        imports = _stdlib_imports(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                target = _target(node, imports, root)
                if target is not None and target not in ALLOWED:
                    name = path.relative_to(root).as_posix()
                    found.append(f"{name}:{node.lineno}: patches {target} for the whole process")
    return found


def main() -> int:
    found = violations()
    for line in found:
        print(f"{line}; use tests.conftest.patch_module", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
