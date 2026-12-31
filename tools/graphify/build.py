"""Build Graphify as one program for this system, test it, and collect what its release needs
(docs/packaging.md#graphify). Run by `.github/workflows/graphify.yml`:

    build.py build <target triple>     dist/graphify-<target>, tested, and its licence texts
    build.py release                   dist/SHA256SUMS and dist/LICENSES.txt, from every build
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Sequence
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST, WORK, SAMPLES = ROOT / "dist", ROOT / "build", ROOT / "samples"
OWN_TEXTS = ROOT / "licenses"
"""Texts of packages that come without one, as `<name>-<version>.txt`."""
LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice)", re.IGNORECASE)
OUTPUT = ("graph.json", "GRAPH_REPORT.md")
TIMEOUT_S = 300


def grammars() -> list[str]:
    """The module of every installed `tree-sitter*` package."""
    names = {d.metadata["Name"].lower().replace("-", "_") for d in metadata.distributions()}
    return sorted(name for name in names if name.startswith("tree_sitter"))


def pyinstaller_args(name: str) -> list[str]:
    return [
        "--onefile",
        "--noconfirm",
        "--clean",
        "--log-level=WARN",
        f"--name={name}",
        f"--distpath={DIST}",
        f"--workpath={WORK}",
        f"--specpath={WORK}",
        "--python-option=hash_seed=0",
        "--collect-submodules=graphify",
        "--collect-data=graphify",
        "--copy-metadata=graphifyy",
        *(f"--collect-all={module}" for module in grammars()),
        str(ROOT / "start.py"),
    ]


def run(command: Sequence[str], env: dict[str, str], cwd: Path) -> None:
    done = subprocess.run(  # noqa: S603 - argument list, no shell
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    if done.returncode != 0:
        said = (done.stdout + done.stderr).decode("utf-8", errors="replace")
        sys.exit(f"error: {command[0]} {command[-1]} exited with code {done.returncode}:\n{said}")


def mapped(command: Sequence[str], env: dict[str, str]) -> dict[str, bytes]:
    """The graph and the report that `command` makes of the samples, always in a folder of
    the same name, since the report names it."""
    with tempfile.TemporaryDirectory() as tmp:
        source, out = Path(tmp, "samples"), Path(tmp, "out")
        shutil.copytree(SAMPLES, source)
        out.mkdir()
        extract = ["extract", str(source), "--code-only", "--out", str(out), "--force"]
        run([*command, *extract], env, out)
        run([*command, "cluster-only", str(out), "--no-label", "--no-viz"], env, out)
        there = str(Path(tmp)).encode()
        found = {name: (out / "graphify-out" / name).read_bytes() for name in OUTPUT}
        return {name: data.replace(there, b"<tmp>") for name, data in found.items()}


def check(program: Path) -> None:
    """The program makes the same graph and report as the unpacked Graphify, and needs
    nothing from the environment but what Windows itself needs to start a program and to
    know the home folder."""
    needed = ("SYSTEMROOT", "TEMP", "USERPROFILE")
    bare = {name: os.environ[name] for name in needed if name in os.environ}
    env = bare if sys.platform == "win32" else {}
    unpacked = mapped([sys.executable, "-m", "graphify"], {**env, "PYTHONHASHSEED": "0"})
    packed = mapped([str(program)], env)
    if different := [name for name in OUTPUT if packed[name] != unpacked[name]]:
        sys.exit(f"error: {program.name} makes another {' and '.join(different)}")
    files = {node.get("source_file") for node in json.loads(packed["graph.json"])["nodes"]}
    if missing := {path.name for path in SAMPLES.iterdir()} - {Path(f).name for f in files if f}:
        sys.exit(f"error: {program.name} finds nothing in {', '.join(sorted(missing))}")


def texts_of(package: metadata.Distribution) -> list[str]:
    name = f"{package.metadata['Name']}-{package.version}"
    found = [
        Path(str(file.locate()))
        for file in package.files or ()
        if ".dist-info" in file.parts[0] and LICENCE_FILE.match(file.name)
    ]
    own = OWN_TEXTS / f"{name}.txt"
    texts = [path.read_text(encoding="utf-8") for path in found or [own] if path.is_file()]
    if not any(text.strip() for text in texts):
        sys.exit(f"error: {name} has no licence text; add {own}")
    return texts


def python_text() -> str:
    places = [Path(sys.base_prefix, "LICENSE.txt"), Path(os.__file__).parent / "LICENSE.txt"]
    for place in places:
        if place.is_file():
            return place.read_text(encoding="utf-8")
    sys.exit("error: this Python has no LICENSE.txt")


def licences(packages: Iterable[metadata.Distribution]) -> dict[str, str]:
    """Every package with its licence text, and Python. PyInstaller's own text covers the
    start program that it puts in front."""
    found = {f"Python {sys.version.split()[0]}": python_text()}
    for package in packages:
        texts = texts_of(package)
        found[f"{package.metadata['Name']} {package.version}"] = "\n\n".join(texts)
    return found


def build(target: str) -> None:
    name = f"graphify-{target}"
    texts = licences(metadata.distributions())  # first: a missing one fails in a second
    subprocess.run(  # noqa: S603 - argument list, no shell
        [sys.executable, "-m", "PyInstaller", *pyinstaller_args(name)], cwd=ROOT, check=True
    )
    program = DIST / (f"{name}.exe" if "windows" in target else name)
    check(program)
    text = json.dumps(texts, indent=1)
    (DIST / f"licences-{target}.json").write_text(text, encoding="utf-8", newline="\n")
    print(f"{program.name}: {program.stat().st_size} bytes, tested")


def release(dist: Path = DIST) -> None:
    """From the builds in `dist`: the sums, and one file with every licence text. The same
    package can bring another text on another system, so each text says whose it is."""
    programs = sorted(dist.glob("graphify-*"))
    if not programs:
        sys.exit("error: no program was built")
    owners: dict[str, dict[str, list[str]]] = {}
    for path in sorted(dist.glob("licences-*.json")):
        target = path.stem.removeprefix("licences-")
        for name, text in json.loads(path.read_text(encoding="utf-8")).items():
            owners.setdefault(name, {}).setdefault(text.strip(), []).append(target)
        path.unlink()
    parts = ["The Graphify program is made of these packages. Each one's licence follows."]
    for name in sorted(owners, key=str.lower):
        for text, targets in owners[name].items():
            where = f" ({', '.join(targets)})" if len(owners[name]) > 1 else ""
            parts.append(f"{'=' * 80}\n{name}{where}\n{'=' * 80}\n\n{text}")
    (dist / "LICENSES.txt").write_text("\n\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    files = [*programs, dist / "LICENSES.txt"]
    sums = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in files]
    (dist / "SHA256SUMS").write_text("".join(sums), encoding="utf-8", newline="\n")
    print("".join(f"{path.stat().st_size:>12}  {path.name}\n" for path in files))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("target")
    commands.add_parser("release")
    options = parser.parse_args()
    if options.command == "build":
        build(options.target)
    else:
        release()


if __name__ == "__main__":
    main()
