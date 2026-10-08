"""Marker discipline tests (Sprint 4 Task 7, UT-4.22). Headless, unmarked."""

from __future__ import annotations

import pathlib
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
    # Assert: strict-markers plus the T2 marker-scoped default deselection.
    assert "--strict-markers" in addopts
    assert '-m "not gui and not linux and not interactive and not contract_live"' in addopts
    for marker in ("not gui", "not linux", "not interactive", "not contract_live"):
        assert marker in addopts
    from tests.test_full_suite_gate import collect_test_nodeids_in_process

    # Act: in-process AST collection over tests/gui/ (no child process)
    gui_nodeids = collect_test_nodeids_in_process("tests/gui/")
    assert gui_nodeids, "expected gui tests collected in-process"
    assert all("::test_" in nodeid for nodeid in gui_nodeids)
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
    # Assert: enumerated T4 platform reason (WinSta0 interactivity is what
    # the platform gate protects; the reason itself is enumerated).
    assert (
        reason
        == "ENVIRONMENT_LIMITED:platform - Windows platform required for interactive desktop tests"
    )
    assert (
        sys.platform != "win32" or "WinSta0" in helper._require_windows_interactive_desktop.__doc__
    )
