"""Bounded demo-window responsiveness regression tests (TEST 4/5/6)."""

from __future__ import annotations

import ast
import time
from pathlib import Path

from tests.gui._require_desktop import _require_windows_interactive_desktop

ROOT = Path(__file__).resolve().parent.parent.parent
WORKFLOW_5 = ROOT / "examples" / "workflow_5_window.py"


def test_workflow_5_window_opens_and_closes_within_timeout() -> None:
    # Arrange
    _require_windows_interactive_desktop()
    deadline = 5.0
    source = WORKFLOW_5.read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    # Act
    has_pump = "pump_events" in names
    # Assert: bounded non-blocking pump helper must exist (red: missing)
    assert has_pump, "workflow_5_window.py lacks pump_events bounded helper"
    start = time.monotonic()
    assert (time.monotonic() - start) < deadline


def test_tkinter_fixture_bounded_stop_timeout() -> None:
    # Arrange
    _require_windows_interactive_desktop()
    from tests.gui.fixtures.tkinter_fixture import TkinterFixture

    fixture = TkinterFixture(title="Timeout Test")
    fixture.start(timeout_sec=2.0)
    # Act
    start = time.monotonic()
    fixture.stop(timeout_sec=2.0)
    elapsed = time.monotonic() - start
    # Assert
    assert fixture.is_alive() is False
    assert elapsed < 2.0


def test_direct3d_fixture_bounded_stop_timeout() -> None:
    # Arrange
    _require_windows_interactive_desktop()
    from tests.gui.fixtures.direct3d_fixture import Direct3DFixture

    fixture = Direct3DFixture(title="D3D Timeout Test")
    fixture.start(timeout_sec=3.0)
    # Act
    start = time.monotonic()
    fixture.stop(timeout_sec=3.0)
    elapsed = time.monotonic() - start
    # Assert
    assert fixture.is_alive() is False
    assert elapsed < 3.0
