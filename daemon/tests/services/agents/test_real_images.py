"""Whether a real model sees a reference image through each backend (opt-in; T101).

Each backend named in ``SPOOLHQ_REAL_BACKENDS`` (``claude``, ``codex``, ``agent-sdk``;
comma-separated) gets a picture of four coloured bands in random order under a neutral
file name and must name the colours from left to right. Codex needs its model in
``SPOOLHQ_CODEX_MODEL``. Read at import, before the autouse fixtures clear ``SPOOLHQ_*``.
"""

import os
import re
import secrets
import struct
import tempfile
import threading
import zlib
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest

from spoolhq.services.agents import (
    AgentEvent,
    AgentPolicy,
    AgentRunner,
    AgentSdkRunner,
    Budget,
    ClaudeCliRunner,
    CodexCliRunner,
    Outcome,
    ToolCall,
    with_images,
)
from tests.conftest import run_git
from tests.services.agents.test_agent_sdk_real_run import KEY

REAL = set(os.environ.get("SPOOLHQ_REAL_BACKENDS", "").split(","))
CODEX_MODEL = os.environ.get("SPOOLHQ_CODEX_MODEL")
COLOURS = {"red": (220, 0, 0), "green": (0, 160, 0), "blue": (0, 0, 220), "yellow": (250, 220, 0)}
IMAGE = "references/picture.png"
PROMPT = (
    "The reference image shows four vertical bands, each in one plain colour (red, green, "
    "blue or yellow). Look at it and name the colours from left to right. Don't run any "
    "command. Reply with only the four names, separated by commas."
)
BACKENDS: dict[str, Callable[[], AgentRunner]] = {
    "agent-sdk": lambda: AgentSdkRunner(model="sonnet"),
    "claude": lambda: ClaudeCliRunner(model="sonnet"),
    "codex": lambda: CodexCliRunner(model=CODEX_MODEL),
}

pytestmark = [pytest.mark.real_agent, pytest.mark.integration]


def bands(colours: Sequence[str], width: int = 100, height: int = 200) -> bytes:
    """A PNG of ``colours`` as vertical bands, left to right."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        checksum = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + checksum

    row = b"\0" + b"".join(bytes(COLOURS[colour]) * width for colour in colours)
    header = struct.pack(">IIBBBBB", width * len(colours), height, 8, 2, 0, 0, 0)
    parts = [(b"IHDR", header), (b"IDAT", zlib.compress(row * height)), (b"IEND", b"")]
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(kind, data) for kind, data in parts)


@pytest.fixture
def cache_repo() -> Iterator[Path]:
    """A repository in ``~/.cache``: Codex refuses to work in a system temp folder."""
    cache = Path.home() / ".cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="spoolhq-images-", dir=cache) as folder:
        run_git(Path(folder), "init", "--quiet", "--initial-branch=main")
        yield Path(folder)


@pytest.mark.parametrize("name", sorted(BACKENDS))
def test_a_real_model_sees_the_reference_image(
    name: str, request: pytest.FixtureRequest, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if name not in REAL:
        pytest.skip(f"needs SPOOLHQ_REAL_BACKENDS={name}")
    if name == "codex" and not CODEX_MODEL:
        pytest.skip("needs SPOOLHQ_CODEX_MODEL")
    if name == "agent-sdk" and KEY is not None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    runner = BACKENDS[name]()
    if not runner.detect().usable:
        pytest.skip(f"{runner.name} is not installed, logged in and able to enforce the policy")
    repo: Path = request.getfixturevalue("cache_repo")
    order = secrets.SystemRandom().sample(sorted(COLOURS), len(COLOURS))
    (repo / IMAGE).parent.mkdir()
    (repo / IMAGE).write_bytes(bands(order))
    policy = with_images(
        AgentPolicy.read_only_for(repo, home, role="planner"), "references", [IMAGE]
    )
    events: list[AgentEvent] = []
    result = runner.run(
        PROMPT,
        policy,
        Budget(max_turns=5, max_usd=None, max_tokens=None, timeout_s=300),
        on_event=events.append,
        cancel=threading.Event(),
    )
    print(f"{runner.name} {result.model}: right {order}, answered {result.summary!r}")
    assert result.outcome is Outcome.COMPLETED, result.error
    assert re.findall("|".join(COLOURS), result.summary.lower()) == order, result.summary
    calls = [event for event in events if isinstance(event, ToolCall)]
    if name == "codex":  # a command could decode the file, which would prove nothing
        assert calls == []
    else:
        assert any(c.name == "Read" and "picture.png" in c.input_summary for c in calls), calls
