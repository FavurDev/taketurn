"""Functional subprocess test for the headless TTIC bridge demo carrier."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path  # noqa: E402 -- stdlib group kept explicit per blueprint

import pytest

from src.instrumentation.protocol import resource_descriptors, tool_descriptors


@pytest.fixture(scope="module")
def _demo_run():
    """Run the demo once with the game interpreter and return the completed process."""
    game_root = Path(__file__).resolve().parents[2]
    demo_path = game_root / "taketurn-demo" / "demos" / "ttic_bridge_demo.py"
    assert demo_path.exists()
    env = dict(os.environ)
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    completed = subprocess.run(
        [sys.executable, str(demo_path)],
        cwd=str(game_root),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    yield completed


def _demo_token_from_source(demo_path: Path) -> str:
    """Read the demo's DEMO_TOKEN constant from its source."""
    source = demo_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "DEMO_TOKEN"
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return node.value.value
    raise AssertionError("DEMO_TOKEN constant not found in demo source")


def test_demo_subprocess_exits_zero_and_prints_transcript(_demo_run):
    """AC-1: demo exits 0 and prints the registration-to-detach transcript."""
    # Arrange
    completed = _demo_run
    expected_tools = [d["name"] for d in tool_descriptors()]
    expected_uris = [d["uri"] for d in resource_descriptors()]

    # Act: (the subprocess run already happened in the fixture)

    # Assert
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert "Traceback" not in completed.stderr
    stdout = completed.stdout
    assert "TTIC_SESSION=favur2048-ttic-demo-session" in stdout
    assert "TTIC_REGISTERED protocolVersion=1" in stdout
    assert "TOOLS (" in stdout
    for name in expected_tools:
        assert name in stdout
    assert "RESOURCES (" in stdout
    for uri in expected_uris:
        assert uri in stdout
    assert "RESET seed=7" in stdout
    board_lines = [line for line in stdout.splitlines() if line.startswith("BOARD ")]
    assert len(board_lines) == 4
    for line in board_lines:
        assert len(line.split()[1:]) == 4
    assert "BRIDGE_STATE=DETACHED" in stdout


def test_demo_output_never_contains_token(_demo_run):
    """AC-2: the demo token never appears in stdout or stderr."""
    # Arrange
    completed = _demo_run
    demo_path = (
        Path(__file__).resolve().parents[2] / "taketurn-demo" / "demos" / "ttic_bridge_demo.py"
    )
    token = _demo_token_from_source(demo_path)

    # Act: (inspect completed.stdout and completed.stderr)

    # Assert
    assert isinstance(token, str) and len(token) > 0
    assert token not in completed.stdout
    assert token not in completed.stderr
