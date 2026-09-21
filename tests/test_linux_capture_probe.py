"""Red-phase headless test suite for the Linux capture probe (Sprint 3 Task 4)."""

# CHANGELOG:
# - Phase 1 Sprint 3 (2026-09-18): created headless suite for Linux capture probe (X11/Wayland/Xvfb).

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "linux" / "capture.py"

ALLOWED_TOP = {
    "ctypes",
    "dataclasses",
    "os",
    "shutil",
    "statistics",
    "subprocess",
    "sys",
    "time",
    "typing",
}
FORBIDDEN = {
    "taketurn",
    "src",
    "xlib",
    "Xlib",
    "PIL",
    "cv2",
    "mss",
    "pydantic",
    "pytest",
    "loguru",
}

VERDICT_RE = (
    r"^CAPTURE_VERDICT: axis=(?P<axis>[a-z_]+) session=(?P<session>[a-z0-9_]+) "
    r"api=(?P<api>[^ ]+) verdict=(?P<verdict>OK|FAIL|BLOCKED|UNSUPPORTED|ENVIRONMENT_LIMITED) "
    r"cost=(?P<cost>\d+\.\d{2})ms content=(?P<content>[^ ]+) "
    r"limitations=(?P<limitations>[^ ]+) env=(?P<env>.*)$"
)


def _load_probe():
    # Arrange helper: load standalone script without package import (ADR-013).
    if not PROBE.exists():
        raise FileNotFoundError(f"probe not yet implemented: {PROBE.as_posix()}")
    spec = importlib.util.spec_from_file_location("linux_capture", str(PROBE))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_pattern_buffer(width=100, height=100, bg=(34, 139, 34), fg=(255, 215, 0)):
    # Arrange helper: BGRA buffer with bg everywhere, fg 20x20 center square.
    buf = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            i = (y * width + x) * 4
            buf[i] = bg[2]
            buf[i + 1] = bg[1]
            buf[i + 2] = bg[0]
            buf[i + 3] = 255
    cx0, cy0 = width // 2 - 10, height // 2 - 10
    for y in range(cy0, cy0 + 20):
        for x in range(cx0, cx0 + 20):
            i = (y * width + x) * 4
            buf[i] = fg[2]
            buf[i + 1] = fg[1]
            buf[i + 2] = fg[0]
    return bytes(buf)


def test_probe_imports_are_stdlib_only():
    # Arrange
    text = PROBE.read_text(encoding="utf-8")
    # Act
    tree = ast.parse(text)
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module.split(".")[0])
    # Assert
    assert mods <= ALLOWED_TOP, f"non-stdlib imports: {sorted(mods - ALLOWED_TOP)}"
    assert not (mods & FORBIDDEN), f"forbidden imports: {sorted(mods & FORBIDDEN)}"


def test_session_detection_x11():
    # Arrange
    probe = _load_probe()
    env_map = {"DISPLAY": ":0"}
    # Act
    session = probe.detect_session(env_map, "linux")
    # Assert
    assert session == "x11"


def test_session_detection_wayland():
    # Arrange
    probe = _load_probe()
    env_map = {"WAYLAND_DISPLAY": "wayland-0"}
    # Act
    session = probe.detect_session(env_map, "linux")
    # Assert
    assert session == "wayland"


def test_session_detection_wayland_precedence():
    # Arrange
    probe = _load_probe()
    env_map = {"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"}
    # Act
    session = probe.detect_session(env_map, "linux")
    # Assert
    assert session == "wayland"


def test_session_detection_headless():
    # Arrange
    probe = _load_probe()
    env_map: dict = {}
    # Act
    session = probe.detect_session(env_map, "linux")
    # Assert
    assert session == "headless"


def test_session_detection_non_linux_platform():
    # Arrange
    probe = _load_probe()
    env_map = {"DISPLAY": ":0"}
    # Act
    session = probe.detect_session(env_map, "win32")
    # Assert
    assert session == "unsupported_platform: win32"


def test_pattern_verification_happy_path():
    # Arrange
    probe = _load_probe()
    buf = _make_pattern_buffer()
    # Act
    matched = probe.verify_rendered_pattern(bytes(buf), 100, 100, (34, 139, 34), (255, 215, 0))
    # Assert
    assert matched is True


def test_black_frame_rejection():
    # Arrange
    probe = _load_probe()
    buf = bytes(100 * 100 * 4)
    # Act
    is_black = probe.is_black_frame(buf, 100, 100)
    matched = probe.verify_rendered_pattern(buf, 100, 100, (34, 139, 34), (255, 215, 0))
    # Assert
    assert is_black is True
    assert matched is False


def test_stale_frame_rejection():
    # Arrange
    probe = _load_probe()
    buf = bytearray(100 * 100 * 4)
    for i in range(0, len(buf), 4):
        buf[i] = 255
        buf[i + 1] = 255
        buf[i + 2] = 255
        buf[i + 3] = 255
    # Act
    matched = probe.verify_rendered_pattern(bytes(buf), 100, 100, (34, 139, 34), (255, 215, 0))
    # Assert
    assert matched is False


def test_undersized_buffer_rejected():
    # Arrange
    probe = _load_probe()
    buf = bytes(100)
    # Act
    is_black = probe.is_black_frame(buf, 100, 100)
    # Assert
    assert is_black is True


def test_cost_measurement_statistics():
    # Arrange
    probe = _load_probe()
    dummy_op = mock.MagicMock()
    seq = iter([0.0, 0.010, 0.010, 0.022, 0.022, 0.037])
    # Act
    with mock.patch.object(probe.time, "perf_counter", side_effect=lambda: next(seq)):
        stats = probe.measure_capture_cost(dummy_op, iterations=3)
    # Assert
    assert stats["min_ms"] == 10.0
    assert stats["median_ms"] == 12.0
    assert stats["max_ms"] == 15.0
    assert stats["sample_count"] == 3


def test_wayland_capture_blocked_is_first_class_verdict():
    # Arrange
    probe = _load_probe()
    mock_client = mock.MagicMock()
    mock_client.CreateSession.side_effect = Exception("access denied by compositor policy")
    # Act
    result = probe.capture_wayland(portal_client=mock_client)
    # Assert
    assert result.ok is False
    assert result.verdict == "BLOCKED"
    assert result.backend_name == "Wayland (xdg-desktop-portal)"
    assert "denied" in result.limitations


def test_wayland_capture_unsupported_when_missing_interface():
    # Arrange
    probe = _load_probe()
    mock_client = mock.MagicMock()
    mock_client.CreateSession.side_effect = Exception(
        "ServiceUnknown: zwlr_screencopy_manager_v1 not advertised"
    )
    # Act
    result = probe.capture_wayland(portal_client=mock_client)
    # Assert
    assert result.ok is False
    assert result.verdict == "UNSUPPORTED"


def test_headless_capability_unsupported_without_xvfb():
    # Arrange
    probe = _load_probe()
    shutil_which = mock.MagicMock(return_value=None)
    # Act
    result = probe.check_headless_capability(shutil_which=shutil_which)
    # Assert
    assert result.ok is False
    assert result.verdict == "UNSUPPORTED"


def test_headless_capability_environment_limited_when_inactive():
    # Arrange
    probe = _load_probe()
    shutil_which = mock.MagicMock(return_value="/usr/bin/Xvfb")
    # Act
    result = probe.check_headless_capability(shutil_which=shutil_which, env_map={})
    # Assert
    assert result.ok is False
    assert result.verdict == "ENVIRONMENT_LIMITED"
    assert "xvfb-run" in result.environment_marker


def test_headless_capability_ok_when_active():
    # Arrange
    probe = _load_probe()
    shutil_which = mock.MagicMock(return_value="/usr/bin/Xvfb")
    # Act
    result = probe.check_headless_capability(shutil_which=shutil_which, env_map={"DISPLAY": ":99"})
    # Assert
    assert result.ok is True
    assert result.verdict == "OK"


def test_non_linux_execution_records_environment_limited(capsys):
    # Arrange
    probe = _load_probe()
    # Act
    with mock.patch.object(probe, "detect_session", return_value="unsupported_platform: win32"):
        exit_code = probe.run_probe()
    # Assert
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "CAPTURE_VERDICT:" in out
    assert "verdict=ENVIRONMENT_LIMITED" in out
    assert "re-run on Linux" in out


def test_verdict_schema_regex_contract():
    # Arrange
    probe = _load_probe()
    # Act
    line = probe.format_verdict(
        "client_area_capture",
        "x11",
        "XGetImage",
        "OK",
        12.34,
        "pattern_verified",
        "none",
        "native",
    )
    m = re.match(VERDICT_RE, line)
    # Assert
    assert m is not None, f"verdict failed regex contract: {line!r}"
    assert m.group("axis") == "client_area_capture"
    assert m.group("session") == "x11"
    assert float(m.group("cost")) == 12.34
    assert m.group("verdict") == "OK"


def test_src_tree_contains_no_probe_code():
    # Arrange
    src_root = ROOT / "src" / "taketurn"
    probe_markers = (
        "probes/linux/capture",
        "probes.linux.capture",
        "probes\\linux\\capture",
        "linux_capture",
    )
    # Act
    offenders: list[str] = []
    if src_root.exists():
        for path in sorted(src_root.rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            if any(m in text for m in probe_markers):
                offenders.append(path.as_posix())
    # Assert
    assert not offenders, f"probe code leaked into src/: {offenders}"
