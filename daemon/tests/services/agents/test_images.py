"""Reference images: which files may reach an agent, and how each backend hands them over (T101)."""

import dataclasses
import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from spoolhq.services.agents import AgentPolicy, Budget, FakeRunner, PolicyError, with_images
from spoolhq.services.agents.codex_config import build_argv
from spoolhq.services.agents.images import (
    ATTACHED,
    MAX_IMAGE_BYTES,
    MAX_IMAGES,
    OPEN_WITH_READ,
    prompt_with_images,
)
from tests.conftest import AGENT_FIXTURES, AGENT_PROMPT
from tests.services.agents.test_contract import ADAPTERS, SUBPROCESS_ADAPTERS, AdapterCase
from tests.services.agents.test_contract import run as run_agent

FOLDER = "docs/ui/references"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 24
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 24


@pytest.fixture
def references(worktree: Path) -> Path:
    folder = worktree / FOLDER
    folder.mkdir(parents=True)
    return folder


@pytest.fixture
def reader(worktree: Path, home: Path) -> AgentPolicy:
    return AgentPolicy.read_only_for(worktree, home, role="planner")


@pytest.fixture
def two(reader: AgentPolicy, references: Path) -> AgentPolicy:
    (references / "home.png").write_bytes(PNG)
    (references / "log in.jpg").write_bytes(JPEG)
    return with_images(reader, FOLDER, [f"{FOLDER}/log in.jpg", f"{FOLDER}/home.png"])


@pytest.fixture
def symlinks(tmp_path: Path) -> None:
    try:
        (tmp_path / "probe").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need extra rights on this system")


def refused(policy: AgentPolicy, *files: str, folder: str = FOLDER) -> str:
    with pytest.raises(PolicyError) as exc:
        with_images(policy, folder, files)
    return str(exc.value)


# --- with_images ------------------------------------------------------------------------


def test_accepted_files_keep_their_order_without_duplicates(
    reader: AgentPolicy, references: Path
) -> None:
    contents = {
        "z.png": PNG,
        "a.jpeg": JPEG,
        "B.JPG": JPEG,
        "log in.PNG": PNG,
        "übersicht.png": PNG,
    }
    for name, content in contents.items():
        (references / name).write_bytes(content)
    names = list(contents)
    policy = with_images(reader, FOLDER, [f"{FOLDER}/{name}" for name in [*names, "z.png"]])
    assert policy.images == tuple(references / name for name in names)
    assert all(path.is_absolute() for path in policy.images)


def test_no_files_means_no_images(reader: AgentPolicy, two: AgentPolicy) -> None:
    assert with_images(reader, FOLDER, []) == reader
    assert with_images(two, FOLDER, []) == reader


def test_a_writing_role_gets_no_images(policy: AgentPolicy, references: Path) -> None:
    (references / "home.png").write_bytes(PNG)
    message = "reference images: only a read-only role gets them, not the implementer"
    assert refused(policy, f"{FOLDER}/home.png") == message


def test_a_bad_folder_is_refused(reader: AgentPolicy, references: Path) -> None:
    (references / "home.png").write_bytes(PNG)
    file = f"{FOLDER}/home.png"
    assert "must be relative" in refused(reader, file, folder=str(references))
    assert "'..'" in refused(reader, file, folder="docs/../docs/ui/references")
    assert "'..'" in refused(reader, file, folder="../elsewhere")  # outside the worktree


@pytest.mark.parametrize(
    ("file", "reason"),
    [
        ("docs/ui/other.png", "outside docs"),
        ("/elsewhere/home.png", "outside docs"),
        (FOLDER, "outside docs"),
        (f"{FOLDER}/../other.png", "must not contain '..'"),
        (f"{FOLDER}/none.png", "missing"),
        (f"{FOLDER}/folder.png", "not a regular file"),
        (f"{FOLDER}/home.gif", "not a PNG or JPEG"),
        (f"{FOLDER}/text.png", "not a PNG or JPEG"),
        (f"{FOLDER}/png.jpg", "a PNG whose name doesn't end in .png"),
        (f"{FOLDER}/jpeg.png", "a JPEG whose name doesn't end in .jpg or .jpeg"),
        (f"{FOLDER}/empty.png", "empty"),
        (f"{FOLDER}/{'x' * 300}.png", "can't be read"),
        *((f"{FOLDER}/a{char}b.png", "its path has") for char in ",\n\x7f`<>\u202e"),
        (f"{FOLDER}/</reference_images>.png", "its path has"),
    ],
)
def test_a_bad_file_is_refused_by_name(
    reader: AgentPolicy, references: Path, file: str, reason: str
) -> None:
    (references.parent / "other.png").write_bytes(PNG)
    (references / "folder.png").mkdir()
    (references / "home.gif").write_bytes(b"GIF89a" + b"\0" * 24)
    (references / "text.png").write_text("not an image", encoding="utf-8")
    (references / "png.jpg").write_bytes(PNG)
    (references / "jpeg.png").write_bytes(JPEG)
    (references / "empty.png").touch()
    if os.name == "nt" and "x" * 300 in file:
        reason = ""  # Windows reports a name this long as missing or unreadable
    message = refused(reader, file)
    assert message.startswith("reference image ")
    assert reason in message
    assert Path(file).stem[-5:] in message or not file.isprintable()
    assert message.isprintable()


def test_the_error_names_the_file_and_the_reason(reader: AgentPolicy, references: Path) -> None:
    (references / "home.gif").write_bytes(b"GIF89a")
    message = "reference image docs/ui/references/home.gif: not a PNG or JPEG"
    assert refused(reader, f"{FOLDER}/home.gif") == message


def test_a_denied_path_is_refused(reader: AgentPolicy, references: Path) -> None:
    (references / "home.png").write_bytes(PNG)
    denied = dataclasses.replace(reader, denied_read_paths=(str(references.parent),))
    assert "agents may not read" in refused(denied, f"{FOLDER}/home.png")


def test_the_size_and_count_limits_are_exact(reader: AgentPolicy, references: Path) -> None:
    big = references / "big.png"
    big.write_bytes(PNG.ljust(MAX_IMAGE_BYTES, b"\0"))
    assert MAX_IMAGE_BYTES == 5 * 1024 * 1024
    assert with_images(reader, FOLDER, [f"{FOLDER}/big.png"]).images == (big,)
    big.write_bytes(PNG.ljust(MAX_IMAGE_BYTES + 1, b"\0"))
    assert "5242881 bytes, at most 5242880" in refused(reader, f"{FOLDER}/big.png")

    files = [f"{FOLDER}/{number}.png" for number in range(MAX_IMAGES + 1)]
    for file in files:
        (reader.worktree / file).write_bytes(PNG)
    assert len(with_images(reader, FOLDER, files[:20]).images) == 20
    assert refused(reader, *files) == "reference images: 21 files, at most 20"


def test_a_symlink_anywhere_on_the_way_is_refused(
    reader: AgentPolicy, references: Path, tmp_path: Path, symlinks: None
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "home.png").write_bytes(PNG)
    (references / "home.png").write_bytes(PNG)
    (references / "link.png").symlink_to(outside / "home.png")
    (references / "inside.png").symlink_to(references / "home.png")
    (references / "sub").symlink_to(outside, target_is_directory=True)
    for name in ("link.png", "inside.png", "sub/home.png"):
        assert "is a symlink" in refused(reader, f"{FOLDER}/{name}")
    (reader.worktree / "refs").symlink_to(references, target_is_directory=True)
    (reader.worktree / "linked").symlink_to(references.parent, target_is_directory=True)
    assert "refs is a symlink" in refused(reader, "refs/home.png", folder="refs")
    folder = "linked/references"
    assert "linked is a symlink" in refused(reader, f"{folder}/home.png", folder=folder)


# --- the prompt and the command line ------------------------------------------------------

LISTED = f"<reference_images>\n1. {FOLDER}/log in.jpg\n2. {FOLDER}/home.png\n</reference_images>\n"


def test_codex_gets_one_flag_per_image_and_nothing_else_changes(
    two: AgentPolicy, reader: AgentPolicy
) -> None:
    flags = [f"--image={path}" for path in two.images]
    plain = build_argv(["codex"], reader, model="m")
    at = plain.index("--model") + 2
    assert plain[at] == "-c"
    # Every override, so every switched-off feature and the sandbox profile, is still there.
    argv = build_argv(["codex"], two, model="m")
    assert argv == [*plain[:at], *flags, *plain[at:]]
    assert not argv[-2].startswith("--image")
    assert not any(arg.startswith("--image") for arg in plain)


def recorded(case: AdapterCase, tmp_path: Path, policy: AgentPolicy) -> dict[str, Any]:
    run_agent(case.make(tmp_path, case.scenario("success_writes_file"), False), policy)
    data: dict[str, Any] = json.loads((tmp_path / "record.json").read_text(encoding="utf-8"))
    return data


@pytest.mark.parametrize("case", SUBPROCESS_ADAPTERS, ids=lambda case: case.name)
def test_each_backend_sends_the_block_only_with_images(
    case: AdapterCase, tmp_path: Path, two: AgentPolicy, reader: AgentPolicy
) -> None:
    plain, given = recorded(case, tmp_path, reader), recorded(case, tmp_path, two)
    assert plain["stdin"] == AGENT_PROMPT
    codex = case.name == "codex-cli"
    intro = ATTACHED if codex else OPEN_WITH_READ
    assert given["stdin"] == f"{AGENT_PROMPT}\n\n{intro}\n\n{LISTED}"
    flags = [arg for arg in given["argv"] if arg.startswith("--image=")]
    assert flags == ([f"--image={path}" for path in two.images] if codex else [])
    if case.name == "claude-code-cli":  # the SDK's settings name a config folder of the run
        assert given["argv"] == plain["argv"]
    if not codex:
        tools = given["argv"].index("--tools")
        assert given["argv"][tools : tools + 6] == plain["argv"][tools : tools + 6]


@pytest.mark.parametrize("case", SUBPROCESS_ADAPTERS, ids=lambda case: case.name)
def test_the_prompt_limit_counts_the_block(
    case: AdapterCase, tmp_path: Path, two: AgentPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    if case.name == "codex-cli":
        return  # no limit of SpoolHQ's own
    module = "claude_cli" if case.name == "claude-code-cli" else "agent_sdk"
    limit = len(AGENT_PROMPT.encode()) + 10
    monkeypatch.setattr(f"spoolhq.services.agents.{module}.MAX_PROMPT_BYTES", limit)
    with pytest.raises(ValueError, match="10 MB"):
        recorded(case, tmp_path, two)


# --- every run checks again ---------------------------------------------------------------


def assert_never_starts(
    case: AdapterCase, tmp_path: Path, policy: AgentPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = case.make(tmp_path, case.scenario("success_writes_file"), False)

    def started() -> None:
        pytest.fail("the backend was asked before the images were checked")

    monkeypatch.setattr(runner, "detect", started)
    with pytest.raises(PolicyError, match="reference image"):
        run_agent(runner, policy)
    assert not (tmp_path / "record.json").exists()
    assert not isinstance(runner, FakeRunner) or runner.calls == []


@pytest.mark.parametrize("case", ADAPTERS, ids=lambda case: case.name)
def test_images_set_by_hand_are_refused_before_a_process_starts(
    case: AdapterCase,
    tmp_path: Path,
    two: AgentPolicy,
    policy: AgentPolicy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG)
    in_repo = two.worktree / "elsewhere.png"
    in_repo.write_bytes(PNG)
    for bad in (
        dataclasses.replace(policy, images=two.images, image_folder=two.image_folder),
        dataclasses.replace(two, images=(outside,)),
        dataclasses.replace(two, images=(in_repo,)),  # in the worktree, not in the folder
        dataclasses.replace(two, image_folder=None),
    ):
        assert_never_starts(case, tmp_path, bad, monkeypatch)


@pytest.mark.integration
def test_a_file_replaced_by_a_symlink_is_refused_on_every_backend(
    tmp_path: Path, two: AgentPolicy, symlinks: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG)
    two.images[1].unlink()
    two.images[1].symlink_to(outside)
    for param in ADAPTERS:
        case = param.values[0]
        assert isinstance(case, AdapterCase)
        assert_never_starts(case, tmp_path, two, monkeypatch)


def test_the_fake_runner_records_the_images(two: AgentPolicy, tmp_path: Path) -> None:
    fake = FakeRunner(AGENT_FIXTURES / "success_writes_file.jsonl")
    budget = Budget(max_turns=1, max_usd=None, max_tokens=None)
    fake.run("x", two, budget, on_event=lambda e: None, cancel=threading.Event())
    assert [policy.images for _, policy in fake.calls] == [two.images]


def test_a_prompt_without_images_is_unchanged(reader: AgentPolicy, tmp_path: Path) -> None:
    assert prompt_with_images("x\n", reader, tmp_path, attached=True) == "x\n"
