"""The published program in its real sandbox. Opt-in: ``SPOOLHQ_REAL_GRAPHIFY`` is its path."""

import json
import sys
from pathlib import Path

import pytest

from spoolhq.services.codegraph.cache import OUT, POINTER, cache_dir, refresh
from spoolhq.services.codegraph.program import Program
from tests.conftest import REAL_GRAPHIFY, TESTS_DIR

SAMPLES = TESTS_DIR.parents[1] / "tools" / "graphify" / "samples"


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or not REAL_GRAPHIFY.is_file(),
    reason="needs Linux and SPOOLHQ_REAL_GRAPHIFY, the published program",
)
def test_the_published_program_maps_the_samples(
    real_graphify: Program, home: Path, tmp_path: Path
) -> None:
    assert refresh(SAMPLES, tmp_path, home).kind == "full"
    again = refresh(SAMPLES, tmp_path, home)
    assert again.kind == "update"
    assert "Community" in again.text
    folder = cache_dir(tmp_path)
    build = json.loads((folder / POINTER).read_text("utf-8"))["build"]
    nodes = json.loads((folder / build / OUT / "graph.json").read_text("utf-8"))["nodes"]
    found = {Path(node["source_file"]).name for node in nodes if node.get("source_file")}
    assert {path.name for path in SAMPLES.iterdir()} <= found
