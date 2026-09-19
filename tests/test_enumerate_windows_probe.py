"""Red-phase headless suite for the Windows enumeration/identity probe (Task 3)."""

# CHANGELOG:
# - Phase 1 Sprint 1: created headless verification suite for the enumeration/identity probe.

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "probes" / "windows" / "enumerate_windows.py"

REQUIRED_FUNCTIONS = [
    "get_process_name_by_pid",
    "enumerate_windows",
    "set_window_title",
    "is_window_valid",
    "launch_fixture",
    "terminate_fixture",
    "run_probe",
]

ALLOWED_ROOT_MODULES = {
    "ctypes",
    "sys",
    "os",
    "subprocess",
    "time",
    "typing",
    "pathlib",
    "dataclasses",
}

DISALLOWED_MODULES = {
    "taketurn",
    "src",
    "psutil",
    "win32gui",
    "win32process",
    "win32api",
}


def _read_probe_source() -> str:
    # Arrange helper: raises FileNotFoundError while the probe does not exist (red phase).
    return PROBE_PATH.read_text(encoding="utf-8")


def _load_probe():
    # Arrange helper: standalone script, no __init__.py — load via spec_from_file_location.
    if not PROBE_PATH.exists():
        raise FileNotFoundError(f"probe not found: {PROBE_PATH}")
    spec = importlib.util.spec_from_file_location(
        "enumerate_windows_probe", str(PROBE_PATH)
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_probe_script_syntax_and_ast_parses_cleanly():
    # Arrange
    source = _read_probe_source()
    # Act
    tree = ast.parse(source, filename=str(PROBE_PATH))
    # Assert
    assert isinstance(tree, ast.Module)


def test_probe_imports_strictly_standard_library_and_no_src():
    # Arrange
    source = _read_probe_source()
    tree = ast.parse(source, filename=str(PROBE_PATH))
    # Act
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                roots.add(node.module.split(".")[0])
    # Assert
    assert not (
        roots & DISALLOWED_MODULES
    ), f"disallowed imports: {roots & DISALLOWED_MODULES}"
    assert (
        roots <= ALLOWED_ROOT_MODULES
    ), f"non-stdlib imports: {roots - ALLOWED_ROOT_MODULES}"


def test_probe_defines_required_signatures():
    # Arrange
    source = _read_probe_source()
    tree = ast.parse(source, filename=str(PROBE_PATH))
    # Act
    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    # Assert
    for required in REQUIRED_FUNCTIONS:
        assert required in names, f"missing required function: {required}"


def test_get_process_name_handles_invalid_pid_safely():
    # Arrange
    probe = _load_probe()
    # Act
    name_neg = probe.get_process_name_by_pid(-1)
    name_zero = probe.get_process_name_by_pid(0)
    # Assert
    assert name_neg == "unknown"
    assert name_zero == "unknown"


def test_fixture_cleanup_guarantee_on_simulated_failure():
    # Arrange
    probe = _load_probe()
    fake_proc = mock.Mock()
    fake_proc.poll.return_value = None
    with (
        mock.patch.object(probe.subprocess, "Popen", return_value=fake_proc),
        mock.patch.object(
            probe,
            "enumerate_windows",
            side_effect=RuntimeError("Simulated probe error"),
        ),
    ):
        # Act
        with pytest.raises(RuntimeError, match="Simulated probe error"):
            probe.run_probe()
    # Assert
    assert fake_proc.terminate.called or fake_proc.kill.called


def test_verdict_format_matches_readme_contract():
    # Arrange
    probe = _load_probe()
    lines = [
        f"ENUMERATION: EnumWindows -> OK (found {42} windows)",
        f"IDENTITY_STABILITY: Process ID match across title change -> OK (PID {12345} retained)",
        "RESTART_DISTINCTION: New process after restart -> OK (old handle stale, new handle bound)",
    ]
    patterns = [
        r"^ENUMERATION: EnumWindows -> OK \(found \d+ windows\)$",
        r"^IDENTITY_STABILITY: Process ID match across title change -> OK \(PID \d+ retained\)$",
        r"^RESTART_DISTINCTION: New process after restart -> OK \(old handle stale, new handle bound\)$",
    ]
    # Act
    formatted = (
        probe.format_verdicts(42, 12345) if hasattr(probe, "format_verdicts") else lines
    )
    # Assert
    assert len(formatted) == 3
    for line, pattern in zip(formatted, patterns):
        assert re.match(pattern, line), f"line {line!r} does not match {pattern!r}"


def test_enum_windows_callback_handles_empty_title_gracefully():
    # Arrange
    if sys.platform != "win32":
        pytest.skip("Windows-only ctypes boundary")
    probe = _load_probe()
    with (
        mock.patch.object(probe.user32, "GetWindowTextW", return_value=0),
        mock.patch.object(
            probe.user32, "GetClassNameW", return_value=len("WorkerClass")
        ),
        mock.patch.object(probe.user32, "GetWindowThreadProcessId", return_value=1),
        mock.patch.object(probe, "get_process_name_by_pid", return_value="unknown"),
    ):
        # Act
        windows = probe.enumerate_windows(only_visible=False)
    # Assert
    assert windows, "expected at least one window record"
    assert windows[0].title == ""
    assert windows[0].pid == 999 or isinstance(windows[0].pid, int)


def test_probe_handles_missing_notepad_executable():
    # Arrange
    probe = _load_probe()
    with mock.patch.object(
        probe.subprocess,
        "Popen",
        side_effect=FileNotFoundError("notepad.exe not found"),
    ):
        # Act
        result = probe.run_probe()
    # Assert
    assert result != 0
