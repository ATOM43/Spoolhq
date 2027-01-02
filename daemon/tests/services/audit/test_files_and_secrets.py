"""The sizes and the secrets in the code."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.audit.model import WEIGHTS
from tests.conftest import run_git
from tests.repo_plan import LINK, commit_special
from tests.services.audit.conftest import AWS, TOKEN, World, found

pytestmark = pytest.mark.integration


def test_sizes_per_ending_and_folder(world: World) -> None:
    world.commit(
        {
            "src/a.py": "x = 1\n" * 3,
            "src/big.py": "x = 1\n" * 501,
            "src/limit.py": "x = 1\n" * 500,
            "Makefile": "all:\n",
            "uv.lock": "x\n" * 900,
            "web/app.min.js": "x\n" * 900,
            "web/node_modules/a.js": "x\n" * 900,
            "logo.png": b"\0" * 900,
        }
    )
    report = world.audit()
    part = report.part("files")
    assert part.numbers == {"files": 4, "lines": 1005, "too_long": 1}
    assert {key: (c.files, c.lines) for key, c in part.endings.items()} == {
        ".py": (3, 1004),
        "(none)": (1, 1),
    }
    assert list(part.folders) == ["src", "."]
    (big,) = found(report, "long_file")
    assert (big.file, big.number, big.text) == (
        "src/big.py",
        501,
        "501 lines, over the limit of 500",
    )


def test_the_limit_and_its_exceptions_are_the_gates(world: World) -> None:
    world.commit({"a.py": "x\n" * 20, "gen/b.py": "x\n" * 20})

    def limit(project: Any) -> None:
        project.gates.max_file_lines = 10
        project.gates.max_file_lines_exempt = ["gen/**"]

    world.settings(limit)
    assert [item.file for item in found(world.audit(), "long_file")] == ["a.py"]
    world.settings(lambda project: setattr(project.gates, "max_file_lines", 0))
    assert found(world.audit(), "long_file") == []


def test_files_only_spoolhq_writes_are_never_too_long(world: World) -> None:
    world.settings(lambda project: setattr(project.gates, "acceptance_dir", "cases/"))
    long = "x\n" * 501
    world.commit({"cases/T01.yaml": long, ".spoolhq/spec.md": long, "cases.py": long})
    assert [item.file for item in found(world.audit(), "long_file")] == ["cases.py"]


def test_many_endings_are_cut(world: World) -> None:
    world.commit({f"a.e{n}": "x\n" for n in range(40)})
    endings = world.audit().part("files").endings
    assert len(endings) == 31 and endings["(other)"].files == 10


def test_nothing_wrong_and_an_empty_commit(world: World) -> None:
    report = world.audit()
    assert [report.part(name).state for name in ("files", "secrets")] == ["measured"] * 2
    assert report.part("files").numbers == {"files": 0, "lines": 0, "too_long": 0}
    assert {item.kind for item in report.findings} == {"no_tests"}


def test_one_finding_per_file_and_pattern_without_the_value(world: World) -> None:
    world.commit({"gone.py": f'k = "{TOKEN}"\n', "a.py": f'\n\nk = "{AWS}"\nj = "{AWS}"\n'})
    world.commit({"gone.py": None})
    report = world.audit()
    (code,) = found(report, "secret")
    assert (code.file, code.line, code.number) == ("a.py", 3, 2)
    assert code.text == "Possible secret (AWS access key id) in lines 3, 4"
    text = report.model_dump_json()
    assert AWS not in text and AWS[4:] not in text
    assert report.part("secrets").numbers == {"secrets": 2, "uncertain": 0, "allowed": 0}


def test_what_may_be_no_secret_is_a_kind_of_its_own(world: World) -> None:
    hidden = "qZ7wX3vB9nM1kL5jH8gF2dS4aP6oI0uY"
    world.settings(lambda project: setattr(project.gates, "test_paths", ["checks/**"]))
    world.commit(
        {
            "a.py": f'k = "{AWS}"\n',
            "entropy.py": f'k = "{hidden}"\n',
            "assigned.py": 'api_key = "abcdefgh12345678"\n',  # spoolhq:allow-secret
            "tests/a.py": f'k = "{AWS}"\n',
            "web/a.test.ts": f'k = "{TOKEN}"\n',
            "checks/a.py": f'k = "{AWS}"\n',
            "README.md": f'k = "{AWS}"\n',
            "docs/a.html": f'k = "{AWS}"\n',
        }
    )
    report = world.audit()
    assert [item.file for item in found(report, "secret")] == ["a.py"]
    maybe = found(report, "maybe_secret")
    assert [item.file for item in maybe] == [
        *("README.md", "assigned.py", "checks/a.py", "docs/a.html"),
        *("entropy.py", "tests/a.py", "web/a.test.ts"),
    ]
    assert report.part("secrets").numbers == {"secrets": 1, "uncertain": 7, "allowed": 0}
    weights = {item.kind: item.weight for item in report.findings}
    assert weights["secret"] > WEIGHTS["long_file", None] > weights["maybe_secret"]
    assert weights["maybe_secret"] > WEIGHTS["lint", None]


def test_allowed_secrets_are_counted_and_no_finding(world: World) -> None:
    world.settings(lambda project: setattr(project.gates, "secret_scan_allow", ["fixtures/**"]))
    world.commit({"fixtures/a.py": f'k = "{AWS}"\n', "b.py": f'k = "{AWS}"\n'}, "without")
    world.commit({"b.py": f'k = "{AWS}"  # spoolhq:allow-secret\n'}, "with the comment")
    report = world.audit()
    assert found(report, "secret") == []
    assert report.part("secrets").numbers == {"secrets": 0, "uncertain": 0, "allowed": 2}


def test_a_value_in_a_name_is_taken_out(world: World) -> None:
    hidden = "qZ7wX3vB9nM1kL5jH8gF2dS4aP6oI0uY"  # only the high-entropy rule knows it
    world.commit({"a.py": f'k = "{hidden}"\n', f"d/{hidden}.py": "x\n" * 600})
    text = world.audit().model_dump_json()
    assert hidden not in text and "[redacted: secret].py" in text


def test_a_path_named_by_a_setting_is_no_secret(world: World) -> None:
    world.commit({"a.py": 'KEYS_PATH = "deploy/production/keys.py"\n'})
    world.commit({"deploy/production/keys.py": "x\n" * 600})
    (long,) = found(world.audit(), "long_file")
    assert long.file == "deploy/production/keys.py"


def test_odd_names_links_and_a_large_file(world: World, tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text(f'k = "{AWS}"\n', encoding="utf-8")
    files: dict[str, str | bytes | None] = {
        "large.txt": b"some words of text\n" * 280_000,  # 5 MB
        "zwölf.py": f'k = "{AWS}"\n',
    }
    if sys.platform == "linux":  # names that the other systems can't have
        files |= {
            "a\nb.py": f'k = "{AWS}"\n',
            "<img src=x onerror=alert(1)>.py": f'k = "{AWS}"\n',
            "\udcff.py": f'k = "{AWS}"\n',
        }
    commit_special(world.repo, "link.py", LINK, str(outside))
    world.commit(files)
    report = world.audit()
    names = {item.file for item in found(report, "secret")}
    assert "zwölf.py" in names and "link.py" not in names and len(names) == len(files) - 1
    if sys.platform == "linux":
        assert {"a\\u{000a}b.py", "\\xff.py", "<img src=x onerror=alert(1)>.py"} <= names
    json.loads(report.model_dump_json().encode("utf-8"))
    assert [item.file for item in found(report, "long_file")] == ["large.txt"]


def test_a_filter_of_the_repository_never_runs(world: World, tmp_path: Path) -> None:
    ran = tmp_path / "ran"
    world.commit({".gitattributes": "*.py filter=evil diff=evil\n", "a.py": "a = 1\n"})
    for key in (
        "filter.evil.smudge",
        "filter.evil.clean",
        "diff.evil.textconv",
        "diff.evil.command",
    ):
        run_git(world.repo, "config", key, f"touch '{ran.as_posix()}' #")
    world.audit()
    assert not ran.exists()
