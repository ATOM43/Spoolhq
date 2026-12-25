"""A tiny ``just`` for tests: runs the recipe named by its argument from ``./justfile``.

A recipe is ``name:`` and indented lines, each run as an argument list without a shell.
``--show <recipe>`` only says, by its exit code, whether the recipe is there.
"""

import shlex
import subprocess
import sys
from pathlib import Path


def main() -> int:
    recipes: dict[str, list[str]] = {}
    path, name = Path("justfile"), ""
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else ():
        if line and not line[0].isspace():
            name = line.rstrip(":")
            recipes[name] = []
        elif line.strip():
            recipes[name].append(line)
    show = sys.argv[1] == "--show"
    recipe = sys.argv[2 if show else 1]
    if recipe not in recipes:
        print(f"error: Justfile does not contain recipe `{recipe}`")
        return 1
    for command in () if show else recipes[recipe]:
        if code := subprocess.run(shlex.split(command), check=False).returncode:  # noqa: S603
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
