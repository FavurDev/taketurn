"""Functional subprocess smoke test for the mcp_adapter_demo.py carrier."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

DEMO_DIR = Path(__file__).resolve().parents[1]
DEMO_SCRIPT = DEMO_DIR / "demos" / "mcp_adapter_demo.py"


@pytest.fixture(scope="module")
def _demo_run() -> subprocess.CompletedProcess[str]:
    """Run demos/mcp_adapter_demo.py once in a headless subprocess."""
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


def test_mcp_adapter_demo_exits_zero_and_prints_transcript(
    _demo_run: subprocess.CompletedProcess[str],
) -> None:
    """Demo exits 0 and prints the negotiated MCP revision and seeded reset transcript."""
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
    assert (
        "MCP_REVISION=2026-07-28" in stdout_lines
    ), f"missing MCP_REVISION in stdout:\n{result.stdout}"
    assert "RESET seed=7" in stdout_lines, f"missing RESET seed=7 in stdout:\n{result.stdout}"
    assert (
        "REVISION_AFTER_FINAL_CALL=2026-07-28" in stdout_lines
    ), f"missing REVISION_AFTER_FINAL_CALL in stdout:\n{result.stdout}"
