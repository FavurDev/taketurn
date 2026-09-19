"""Test suite for the Windows GDI client-area capture probe (test_gdi_01..08)."""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "windows" / "capture_gdi.py"
README = ROOT / "probes" / "README.md"

ALLOWED_TOP = {"ctypes", "sys", "time", "tkinter", "typing", "dataclasses"}
FORBIDDEN = {
    "taketurn",
    "src",
    "pywin32",
    "win32api",
    "pydantic",
    "pytest",
    "loguru",
    "mss",
    "PIL",
    "cv2",
}

VERDICT_RE = (
    r"^CLIENT_AREA_CAPTURE: (?P<api>[^->]+) -> (?P<status>OK|FAIL) "
    r"\(cost: (?P<cost>\d+\.\d{2}) ms, content: (?P<content>[^,]+), "
    r"modality: (?P<modality>[^,]+), limitations: (?P<limits>[^)]+)\)$"
)


def _load_probe():
    # Arrange helper: load standalone script without package import (ADR-013).
    if not PROBE.exists():
        raise FileNotFoundError(f"probe not yet implemented: {PROBE.as_posix()}")
    spec = importlib.util.spec_from_file_location("capture_gdi", str(PROBE))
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


def test_gdi_01_probe_imports_are_stdlib_only():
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


def test_gdi_02_verify_rendered_pattern_success():
    # Arrange
    probe = _load_probe()
    buf = _make_pattern_buffer()
    # Act
    result = probe.verify_rendered_pattern(buf, 100, 100, (34, 139, 34), (255, 215, 0))
    # Assert
    assert result is True


def test_gdi_03_black_frame_rejected():
    # Arrange
    probe = _load_probe()
    buf = bytes(100 * 100 * 4)
    # Act
    black = probe.is_black_frame(buf, 100, 100)
    matched = probe.verify_rendered_pattern(buf, 100, 100, (34, 139, 34), (255, 215, 0))
    # Assert
    assert black is True
    assert matched is False


def test_gdi_04_stale_frame_rejected():
    # Arrange
    probe = _load_probe()
    buf = bytearray(100 * 100 * 4)
    for i in range(0, len(buf), 4):
        buf[i] = 255
        buf[i + 1] = 255
        buf[i + 2] = 255
        buf[i + 3] = 255
    # Act
    result = probe.verify_rendered_pattern(
        bytes(buf), 100, 100, (34, 139, 34), (255, 215, 0)
    )
    # Assert
    assert result is False


def test_gdi_05_verdict_output_format_and_regex():
    # Arrange
    probe = _load_probe()
    # Act
    verdict = probe.format_verdict(
        api_name="GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap + SelectObject + BitBlt + GetDIBits",
        status="OK",
        cost_ms=14.25,
        modality="interactive (local console session: WinSta0)",
        limitations="none",
        content_status="pattern verified",
    )
    m = re.match(VERDICT_RE, verdict)
    # Assert
    assert m is not None, f"verdict failed regex contract: {verdict!r}"
    assert "BitBlt" in m.group("api")
    assert float(m.group("cost")) == 14.25
    assert "interactive" in m.group("modality")
    assert m.group("status") == "OK"


def test_gdi_06_modality_detection_and_marker_presence():
    # Arrange
    probe = _load_probe()
    probe.user32.GetProcessWindowStation = mock.MagicMock(return_value=1234)
    probe.user32.GetSystemMetrics = mock.MagicMock(return_value=0)

    def _winsta_ok(h, cls, buf, size, needed):
        buf.value = "WinSta0"
        return True

    def _winsta_svc(h, cls, buf, size, needed):
        buf.value = "Service-0x0-3e7$"
        return True

    # Act: interactive case
    probe.user32.GetUserObjectInformationW = mock.MagicMock(side_effect=_winsta_ok)
    interactive = probe.detect_execution_modality()
    # Assert
    assert interactive.startswith("interactive")
    assert "WinSta0" in interactive
    # Act: detached case
    probe.user32.GetUserObjectInformationW = mock.MagicMock(side_effect=_winsta_svc)
    detached = probe.detect_execution_modality()
    # Assert
    assert detached.startswith("detached")


def test_gdi_07_gdi_resource_cleanup_invariants():
    # Arrange
    probe = _load_probe()
    hwnd = 4242
    calls: dict[str, list] = {"DeleteObject": [], "DeleteDC": [], "ReleaseDC": []}
    probe.user32.GetClientRect = mock.MagicMock(
        side_effect=lambda h, r: (
            setattr(r, "left", 0),
            setattr(r, "top", 0),
            setattr(r, "right", 100),
            setattr(r, "bottom", 100),
            True,
        )[-1],
        create=True,
    )
    probe.user32.GetDC = mock.MagicMock(return_value=11, create=True)
    probe.gdi32.CreateCompatibleDC = mock.MagicMock(return_value=22, create=True)
    probe.gdi32.CreateCompatibleBitmap = mock.MagicMock(return_value=33, create=True)
    probe.gdi32.SelectObject = mock.MagicMock(return_value=44, create=True)
    probe.gdi32.BitBlt = mock.MagicMock(return_value=True, create=True)
    probe.gdi32.GetDIBits = mock.MagicMock(
        side_effect=OSError("simulated GetDIBits failure"), create=True
    )
    probe.gdi32.DeleteObject = mock.MagicMock(
        side_effect=lambda h: calls["DeleteObject"].append(h), create=True
    )
    probe.gdi32.DeleteDC = mock.MagicMock(
        side_effect=lambda h: calls["DeleteDC"].append(h), create=True
    )
    probe.user32.ReleaseDC = mock.MagicMock(
        side_effect=lambda h, d: calls["ReleaseDC"].append((h, d)), create=True
    )
    # Act
    try:
        probe.capture_window_client_area(hwnd)
    except OSError:
        pass
    # Assert
    assert calls["DeleteObject"] == [33]
    assert calls["DeleteDC"] == [22]
    assert calls["ReleaseDC"] == [(hwnd, 11)]


def test_gdi_08_readme_entry_present():
    # Arrange
    text = README.read_text(encoding="utf-8")
    # Act
    has_entry = "probes/windows/capture_gdi.py" in text
    has_run = "poetry run python probes/windows/capture_gdi.py" in text
    # Assert
    assert has_entry, "README missing capture_gdi.py entry"
    assert has_run, "README missing run command"
    assert "Expected observable output" in text
    assert "What it proves" in text
