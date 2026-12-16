"""Functional subprocess test for the Sub-suite 4 TTIC demo carrier."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def _demo_run():
    """Run the demo once with the demo interpreter and return the completed process."""
    game_root = Path(__file__).resolve().parents[2]
    demo_path = game_root / "taketurn-demo" / "demos" / "subsuite4_demo.py"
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
        timeout=120,
        check=False,
    )
    yield completed


def test_demo_subprocess_exits_zero_and_prints_transcript(_demo_run):
    """AC-1: demo exits 0 and prints the registration-to-detach transcript."""
    # Arrange
    completed = _demo_run

    # Act: (the subprocess run already happened in the fixture)

    # Assert
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert "Traceback" not in completed.stderr
    assert "DEMO_ERROR" not in completed.stderr
    stdout = completed.stdout
    assert "TTIC_SESSION=" in stdout
    assert "TTIC_REGISTERED protocolVersion=ttic/1" in stdout
    assert "TOOLS (" in stdout
    assert "RESOURCES (" in stdout
    assert "game://state" in stdout
    assert "RESET seed=7" in stdout
    board_lines = [line for line in stdout.splitlines() if line.startswith("BOARD ")]
    assert len(board_lines) == 4
    for line in board_lines:
        assert len(line.split()[1:]) == 4
    assert "BRIDGE_STATE=DETACHED" in stdout
    assert "GAME_ALIVE_AFTER_DETACH=True" in stdout
    assert "TOKEN_CHECK=pass" in stdout


def test_demo_output_never_contains_token(_demo_run):
    """AC-2: the demo's own token check passed and no token marker leaks."""
    # Arrange
    completed = _demo_run

    # Act: (inspect completed.stdout and completed.stderr)

    # Assert
    assert "TOKEN_CHECK=pass" in completed.stdout
    assert "TAKETURN_TTIC_TOKEN" not in completed.stdout
    assert "TAKETURN_TTIC_TOKEN" not in completed.stderr
