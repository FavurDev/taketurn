"""Functional subprocess test for the simulate_tools_demo.py carrier (Phase 6 Sprint 1 Task 7)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

DEMO_DIR = Path(__file__).resolve().parents[1]
DEMO_SCRIPT = DEMO_DIR / "demos" / "simulate_tools_demo.py"


@pytest.fixture(scope="module")
def _demo_run() -> subprocess.CompletedProcess[str]:
    """Run demos/simulate_tools_demo.py once in a headless subprocess."""
    env = dict(os.environ)
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    return subprocess.run(
        [sys.executable, str(DEMO_SCRIPT)],
        cwd=str(DEMO_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_demo_subprocess_exits_zero_and_prints_surface(
    _demo_run: subprocess.CompletedProcess[str],
) -> None:
    """Demo exits 0 and prints TOOLS_MCP=10, TOOLS_TTIC=10, PARITY=identical, and SIMULATE_MOVE."""
    # Arrange
    result = _demo_run
    stdout_lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    stderr = result.stderr

    # Act / Assert
    assert (
        result.returncode == 0
    ), f"demo failed (rc={result.returncode})\nstdout:\n{result.stdout}\nstderr:\n{stderr}"
    assert "Traceback" not in stderr, f"Traceback in stderr:\n{stderr}"
    assert "DEMO_ERROR" not in stderr, f"DEMO_ERROR in stderr:\n{stderr}"
    assert "TOOLS_MCP=10" in stdout_lines, f"missing TOOLS_MCP=10 in stdout:\n{result.stdout}"
    assert "TOOLS_TTIC=10" in stdout_lines, f"missing TOOLS_TTIC=10 in stdout:\n{result.stdout}"
    assert (
        "PARITY=identical" in stdout_lines
    ), f"missing PARITY=identical in stdout:\n{result.stdout}"
    assert any(
        line.startswith("SIMULATE_MOVE ") for line in stdout_lines
    ), f"missing SIMULATE_MOVE line in stdout:\n{result.stdout}"
