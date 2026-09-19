"""Red-phase headless suite for the Linux enumeration/identity probe (Sprint 3 Task 1)."""

# CHANGELOG:
# - Phase 1 Sprint 3 (2026-09-18): created headless suite for Linux enumeration/identity probe.

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "probes" / "linux" / "enumerate_windows.py"

VERDICT_RE = re.compile(
    r"^AXIS: [A-Z_]+ \| SESSION: [a-z0-9_]+ \| API: [^|]+ \| VERDICT: [A-Z_]+ \| LIMITATIONS: [^|]+ \| ENV: [a-z0-9_]+$"
)

REQUIRED_NAMES = [
    "WindowInfo",
    "ProbeConfig",
    "detect_session_type",
    "parse_arguments",
    "format_verdict",
    "enumerate_x11_windows",
    "derive_wayland_verdict",
    "get_process_name_by_pid",
    "verify_identity_stability",
    "run_probe",
]

ALLOWED_ROOT_MODULES = {
    "ctypes",
    "sys",
    "os",
    "subprocess",
    "time",
    "typing",
    "dataclasses",
    "pathlib",
}

DISALLOWED_MODULES = {"taketurn", "src", "psutil", "pyautogui"}


def _read_probe_source() -> str:
    # Arrange helper: raises FileNotFoundError while the probe does not exist (red phase).
    return PROBE_PATH.read_text(encoding="utf-8")


def _load_probe():
    # Arrange helper: standalone script — load via spec_from_file_location.
    if not PROBE_PATH.exists():
        raise FileNotFoundError(f"probe not found: {PROBE_PATH}")
    spec = importlib.util.spec_from_file_location(
        "linux_enumerate_windows_probe", str(PROBE_PATH)
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Group 1: session detection mapping
def test_session_detection_wayland_primary():
    # Arrange
    probe = _load_probe()
    # Act
    result = probe.detect_session_type(
        {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
    )
    # Assert
    assert result == "wayland"


def test_session_detection_x11_pure():
    # Arrange
    probe = _load_probe()
    # Act
    result = probe.detect_session_type({"WAYLAND_DISPLAY": "", "DISPLAY": ":0"})
    # Assert
    assert result == "x11"


def test_session_detection_headless_empty():
    # Arrange
    probe = _load_probe()
    # Act
    result = probe.detect_session_type({"WAYLAND_DISPLAY": "", "DISPLAY": ""})
    # Assert
    assert result == "headless"


def test_session_detection_whitespace_or_none():
    # Arrange
    probe = _load_probe()
    # Act
    result = probe.detect_session_type({"WAYLAND_DISPLAY": "   ", "DISPLAY": None})
    # Assert
    assert result == "headless"


# Group 2: verdict derivation
def test_verdict_derivation_wayland_blocked():
    # Arrange
    probe = _load_probe()
    # Act
    line = probe.derive_wayland_verdict()
    # Assert
    assert "AXIS: TOP_LEVEL_ENUMERATION" in line
    assert "SESSION: wayland" in line
    assert "VERDICT: BLOCKED" in line
    assert "Wayland client isolation" in line


def test_verdict_derivation_environment_limited_on_windows(capsys):
    # Arrange
    probe = _load_probe()
    # Act
    with mock.patch.object(probe.sys, "platform", "win32"):
        code = probe.run_probe([])
    # Assert
    out = capsys.readouterr().out
    assert code == 0
    assert "VERDICT: ENVIRONMENT_LIMITED" in out
    assert "RE-RUN INSTRUCTION: Execute on native Linux desktop" in out


def test_verdict_derivation_headless_limited(capsys):
    # Arrange
    probe = _load_probe()
    # Act
    with (
        mock.patch.object(probe.sys, "platform", "linux"),
        mock.patch.object(probe, "detect_session_type", return_value="headless"),
    ):
        code = probe.run_probe([])
    # Assert
    out = capsys.readouterr().out
    assert code == 0
    assert "VERDICT: ENVIRONMENT_LIMITED" in out
    assert "no active display server" in out


def test_verdict_derivation_x11_mock_success(capsys):
    # Arrange
    probe = _load_probe()
    wins = [
        probe.WindowInfo(
            handle=1,
            title="t",
            class_name="c",
            pid=100,
            process_name="p",
            is_visible=True,
        ),
    ]
    # Act
    with (
        mock.patch.object(probe.sys, "platform", "linux"),
        mock.patch.object(probe, "detect_session_type", return_value="x11"),
        mock.patch.object(probe, "enumerate_x11_windows", return_value=wins),
        mock.patch.object(
            probe, "verify_identity_stability", return_value=(True, "PID 100 retained")
        ),
    ):
        code = probe.run_probe([])
    # Assert
    out = capsys.readouterr().out
    assert code == 0
    assert "VERDICT: OK" in out
    assert "IDENTITY_STABILITY" in out


def test_verdict_derivation_identity_stability_retains_pid():
    # Arrange
    probe = _load_probe()
    wins = [
        probe.WindowInfo(
            handle=7,
            title="new",
            class_name="c",
            pid=4242,
            process_name="p",
            is_visible=True,
        ),
    ]
    # Act
    with mock.patch.object(probe, "enumerate_x11_windows", return_value=wins):
        ok, _ = probe.verify_identity_stability(4242, 7, "new")
    # Assert
    assert ok is True
    # Arrange (mismatch)
    wins_bad = [
        probe.WindowInfo(
            handle=7,
            title="new",
            class_name="c",
            pid=9999,
            process_name="p",
            is_visible=True,
        ),
    ]
    # Act
    with mock.patch.object(probe, "enumerate_x11_windows", return_value=wins_bad):
        ok_bad, _ = probe.verify_identity_stability(4242, 7, "new")
    # Assert
    assert ok_bad is False


# Group 3: argument validation
def test_arg_validation_unsupported_session():
    # Arrange
    probe = _load_probe()
    # Act & Assert
    with pytest.raises(ValueError, match="Unsupported session type"):
        probe.parse_arguments(["--session", "unsupported_protocol"])


def test_arg_validation_missing_session_val():
    # Arrange
    probe = _load_probe()
    # Act & Assert
    with pytest.raises(ValueError, match="Missing value for --session"):
        probe.parse_arguments(["--session"])


def test_arg_validation_negative_timeout():
    # Arrange
    probe = _load_probe()
    # Act & Assert
    with pytest.raises(ValueError, match="Timeout must be positive"):
        probe.parse_arguments(["--timeout", "-10"])


def test_arg_validation_unrecognized_flag():
    # Arrange
    probe = _load_probe()
    # Act & Assert
    with pytest.raises(ValueError, match="Unrecognized argument"):
        probe.parse_arguments(["--foo"])


def test_arg_validation_cli_exit_code(capsys):
    # Arrange
    probe = _load_probe()
    # Act
    code = probe.run_probe(["--invalid-flag"])
    # Assert
    err = capsys.readouterr().err
    assert code == 3
    assert "VERDICT: USAGE_ERROR" in err


# Group 4: verdict schema regex contract
def test_verdict_format_regex_contract():
    # Arrange
    probe = _load_probe()
    axes = [
        "SESSION_DETECTION",
        "TOP_LEVEL_ENUMERATION",
        "IDENTITY_STABILITY",
        "WAYLAND_RESTRICTION",
    ]
    # Act & Assert
    for axis in axes:
        line = probe.format_verdict(
            axis, "x11", "libX11.so.6", "OK", "none", "native_linux"
        )
        assert VERDICT_RE.match(line), f"line {line!r} does not match schema"


def test_probe_stdout_schema_adherence(capsys):
    # Arrange
    probe = _load_probe()
    # Act
    with mock.patch.object(probe.sys, "platform", "win32"):
        probe.run_probe([])
    # Assert
    out = capsys.readouterr().out
    verdict_lines = [ln for ln in out.splitlines() if ln.startswith("AXIS:")]
    assert verdict_lines, "expected at least one verdict line"
    for line in verdict_lines:
        assert VERDICT_RE.match(line), f"line {line!r} does not match schema"


# Group 5: AST / ADR-013 boundary
def test_probe_syntax_and_ast_parses_cleanly():
    # Arrange
    source = _read_probe_source()
    # Act
    tree = ast.parse(source, filename=str(PROBE_PATH))
    # Assert
    assert isinstance(tree, ast.Module)


def test_probe_imports_strictly_stdlib_and_ctypes():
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
    names = {
        n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))
    }
    # Assert
    for required in REQUIRED_NAMES:
        assert required in names, f"missing required: {required}"
