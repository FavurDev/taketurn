"""Marker discipline tests (Sprint 4 Task 7, UT-4.22). Headless, unmarked."""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tomllib
from typing import cast
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / "pyproject.toml"


def _load_pytest_config() -> dict[str, object]:
    # Arrange + Act
    with open(PYPROJECT, "rb") as handle:
        data = tomllib.load(handle)
    # Assert shape
    assert "tool" in data and "pytest" in data["tool"] and "ini_options" in data["tool"]["pytest"]
    section = data["tool"]["pytest"]["ini_options"]
    assert isinstance(section, dict)
    return cast("dict[str, object]", dict(section))


def test_pytest_markers_registered_ut_4_22a() -> None:
    # Arrange
    config = _load_pytest_config()
    # Act
    raw_markers = config.get("markers", [])
    assert isinstance(raw_markers, list)
    markers = "\n".join(str(entry) for entry in raw_markers)
    # Assert
    assert "gui:" in markers
    assert "windows:" in markers
    assert "d3d:" in markers


def test_gui_skip_gated_by_desktop_probe_ut_4_22b() -> None:
    # Arrange
    config = _load_pytest_config()
    # Act
    addopts = str(config.get("addopts", ""))
    # Assert: strict-markers only; gui tests collectable by default.
    assert "--strict-markers" in addopts
    assert "not gui" not in addopts
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/gui/", "--collect-only", "-q", "--no-header"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        timeout=120,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert re.search(r"\d+ deselected", combined) is None
    # Assert: skip mechanism is the _require_desktop.py pytest.skip gate.
    helper_path = ROOT / "tests" / "gui" / "_require_desktop.py"
    helper_source = helper_path.read_text(encoding="utf-8")
    assert "pytest.skip" in helper_source
    assert "ENVIRONMENT_LIMITED" in helper_source


def test_gui_skip_without_winsta0_ut_4_22c() -> None:
    # Arrange
    import pytest

    from tests.gui import _require_desktop as helper

    # Act: simulate a non-Windows host.
    with mock.patch.object(sys, "platform", "linux"):
        try:
            helper._require_windows_interactive_desktop()
        except pytest.skip.Exception as exc:
            reason = str(exc.value) if hasattr(exc, "value") else str(exc)
        else:
            raise AssertionError("expected pytest.skip on linux platform")
    # Assert
    assert "ENVIRONMENT_LIMITED" in reason
    assert "WinSta0" in reason
