"""Test suite for the bounds/coordinate/DPI/multi-monitor probe (TEST-T4-01..12)."""

# CHANGELOG:
# - Phase 1 Sprint 1: created headless verification suite for the bounds/DPI probe.

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "windows" / "bounds_and_dpi.py"
README = ROOT / "probes" / "README.md"

ALLOWED_TOP = {"ctypes", "sys", "tkinter", "typing"}
FORBIDDEN = {
    "taketurn",
    "src",
    "pywin32",
    "win32api",
    "pydantic",
    "pytest",
    "loguru",
    "enumerate_windows",
    "focus_and_input",
    "fixture_server",
}


def _load_probe():
    # Arrange helper: load standalone script without package import (ADR-013).
    if not PROBE.exists():
        pytest.skip(f"probe not yet implemented: {PROBE.as_posix()}")
    spec = importlib.util.spec_from_file_location("bounds_and_dpi", str(PROBE))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_t4_01_probe_imports_are_stdlib_only():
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


def test_t4_02_fixture_window_lifecycle_and_class_name():
    # Arrange
    probe = _load_probe()
    fake_root = mock.MagicMock()
    fake_root.winfo_id.return_value = 4242
    with mock.patch.object(probe.tkinter, "Tk", return_value=fake_root):
        with mock.patch.object(
            probe.user32, "GetAncestor", return_value=0, create=True
        ):
            # Act
            fixture = probe.FixtureWindow()
            hwnd = fixture.hwnd
            cls = fixture.win_class
            fixture.teardown()
    # Assert
    assert isinstance(hwnd, int) and hwnd != 0
    assert cls == "TkTopLevel"
    fake_root.destroy.assert_called_once()
    fake_root.quit.assert_called_once()


def test_t4_03_bounds_axis_output_format_and_delta():
    # Arrange
    probe = _load_probe()
    hwnd = 4242
    with (
        mock.patch.object(probe.user32, "GetClientRect", create=True) as gcr,
        mock.patch.object(probe.user32, "GetWindowRect", create=True) as gwr,
    ):

        def _gcr(h, r):
            r.left, r.top, r.right, r.bottom = 0, 0, 400, 300
            return True

        def _gwr(h, r):
            r.left, r.top, r.right, r.bottom = 100, 100, 516, 439
            return True

        gcr.side_effect = _gcr
        gwr.side_effect = _gwr
        # Act
        data = probe.measure_bounds(hwnd)
    # Assert
    assert data["decoration_dx"] == 16
    assert data["decoration_dy"] == 39
    assert data["decoration_dx"] >= 0 and data["decoration_dy"] >= 0
    assert (
        data["verdict"]
        == "BOUNDS: GetClientRect / GetWindowRect -> OK (decoration delta: dx=16, dy=39)"
    )


def test_t4_04_coordinate_roundtrip_zero_tolerance():
    # Arrange
    probe = _load_probe()
    hwnd = 4242
    origin = (108, 131)
    with (
        mock.patch.object(probe.user32, "ClientToScreen", create=True) as c2s,
        mock.patch.object(probe.user32, "ScreenToClient", create=True) as s2c,
    ):

        def _c2s(h, pt):
            pt.x += origin[0]
            pt.y += origin[1]
            return True

        def _s2c(h, pt):
            pt.x -= origin[0]
            pt.y -= origin[1]
            return True

        c2s.side_effect = _c2s
        s2c.side_effect = _s2c
        # Act
        data = probe.measure_roundtrip(hwnd, 50, 50)
    # Assert
    assert (data["recovered_x"], data["recovered_y"]) == (50, 50)
    assert data["total_delta"] == 0
    assert data["total_delta"] <= data["tolerance_px"] == 0
    assert data["verdict"] == (
        "COORDINATE_ROUNDTRIP: Client-to-screen-to-client via MapWindowPoints"
        " -> OK (delta 0 px, tolerance 0 px)"
    )


@pytest.mark.parametrize(
    ("dpi", "scale"), [(96, "1.00"), (120, "1.25"), (144, "1.50"), (192, "2.00")]
)
def test_t4_05_dpi_awareness_scale_factor_calculation(dpi, scale):
    # Arrange
    probe = _load_probe()
    with mock.patch.object(
        probe.user32, "GetDpiForWindow", return_value=dpi, create=True
    ):
        # Act
        data = probe.measure_dpi(4242)
    # Assert
    assert abs(data["scale_factor"] - dpi / 96.0) < 0.01
    assert (
        data["verdict"]
        == f"DPI_AWARENESS: GetDpiForWindow -> OK (DPI={dpi}, scale={scale}x)"
    )


def test_t4_06_multimonitor_geometry_and_environment_limited():
    # Arrange
    probe = _load_probe()
    # Act / Assert scenario 1: two monitors
    with mock.patch.object(
        probe,
        "enumerate_monitors",
        return_value=[{"rect": (0, 0, 1920, 1080)}, {"rect": (1920, 0, 3840, 1080)}],
    ):
        data = probe.measure_monitors()
    assert data["verdict"] == "MULTI_MONITOR: EnumDisplayMonitors -> OK (monitors=2)"
    assert data["status"] == "OK"
    # Act / Assert scenario 2: single monitor
    with mock.patch.object(
        probe, "enumerate_monitors", return_value=[{"rect": (0, 0, 1920, 1080)}]
    ):
        data = probe.measure_monitors()
    assert "ENVIRONMENT_LIMITED: single monitor" in data["verdict"]
    assert "count=1" in data["verdict"]
    assert data["status"] == "ENVIRONMENT_LIMITED: single monitor"
    # Act / Assert scenario 3: zero monitors
    with mock.patch.object(probe, "enumerate_monitors", return_value=[]):
        data = probe.measure_monitors()
    assert "ENVIRONMENT_LIMITED" in data["verdict"]
    assert "count=0" in data["verdict"]
    assert data["status"] == "ENVIRONMENT_LIMITED: no monitors enumerated"


def test_t4_07_verdict_lines_match_readme_contract():
    # Arrange: drive the probe's real axis functions under mock
    probe = _load_probe()
    with (
        mock.patch.object(probe.user32, "GetClientRect", create=True) as gcr,
        mock.patch.object(probe.user32, "GetWindowRect", create=True) as gwr,
        mock.patch.object(probe.user32, "ClientToScreen", create=True) as c2s,
        mock.patch.object(probe.user32, "ScreenToClient", create=True) as s2c,
        mock.patch.object(
            probe.user32, "GetDpiForWindow", return_value=96, create=True
        ),
        mock.patch.object(
            probe,
            "enumerate_monitors",
            return_value=[
                {"rect": (0, 0, 1920, 1080)},
                {"rect": (1920, 0, 3840, 1080)},
            ],
        ),
    ):

        def _gcr(h, r):
            r.left, r.top, r.right, r.bottom = 0, 0, 400, 300
            return True

        def _gwr(h, r):
            r.left, r.top, r.right, r.bottom = 100, 100, 516, 439
            return True

        def _c2s(h, pt):
            pt.x += 108
            pt.y += 131
            return True

        def _s2c(h, pt):
            pt.x -= 108
            pt.y -= 131
            return True

        gcr.side_effect = _gcr
        gwr.side_effect = _gwr
        c2s.side_effect = _c2s
        s2c.side_effect = _s2c
        # Act: capture real formatted output from probe functions
        sample = "\n".join(
            [
                probe.measure_bounds(4242)["verdict"],
                probe.measure_roundtrip(4242, 50, 50)["verdict"],
                probe.measure_dpi(4242)["verdict"],
                probe.measure_monitors()["verdict"],
            ]
        )
    patterns = [
        r"^BOUNDS: GetClientRect / GetWindowRect -> OK \(decoration delta: dx=\d+, dy=\d+\)$",
        r"^COORDINATE_ROUNDTRIP: Client-to-screen-to-client via MapWindowPoints -> OK \(delta \d+ px, tolerance \d+ px\)$",
        r"^DPI_AWARENESS: GetDpiForWindow -> OK \(DPI=\d+, scale=[0-9.]+x\)$",
        r"^MULTI_MONITOR: EnumDisplayMonitors -> OK \((monitors=\d+|ENVIRONMENT_LIMITED: single monitor.*)\)$",
    ]
    # Assert
    results = [re.search(p, sample, re.M) for p in patterns]
    assert all(
        r is not None for r in results
    ), f"real probe output failed contract:\n{sample}"


def test_t4_08_coordinate_conversion_findings_section_structure():
    # Arrange
    probe = _load_probe()
    # Act
    text = probe.render_findings(
        {
            "dpi_value": 96,
            "scale_factor": 1.0,
            "client": (0, 0, 400, 300),
            "window": (100, 100, 516, 439),
            "dx": 16,
            "dy": 39,
            "monitor_status": "OK",
        }
    )
    # Assert
    assert "=== COORDINATE_CONVERSION_FINDINGS ===" in text
    assert "======================================" in text
    assert "MAPPING_RULE: Screen_X = Client_X + ClientOrigin_Screen_X" in text
    assert "MAPPING_RULE: Screen_Y = Client_Y + ClientOrigin_Screen_Y" in text
    assert "WINDOW_CLASS: TkTopLevel" in text
    assert re.search(r"DPI_VALUE: \d+", text)
    assert re.search(r"DPI_SCALE_FACTOR: [0-9.]+", text)
    assert "CLIENT_RECT:" in text and "WINDOW_RECT:" in text
    assert "DECORATION_DELTA:" in text and "TOLERANCE_PX: 0" in text


def test_t4_09_edge_cases_and_fallbacks():
    # Arrange
    probe = _load_probe()
    # Act subtest A: awareness fallback
    with (
        mock.patch.object(
            probe.user32,
            "SetProcessDpiAwarenessContext",
            side_effect=OSError("no"),
            create=True,
        ),
        mock.patch.object(
            probe.shcore, "SetProcessDpiAwareness", return_value=True, create=True
        ),
    ):
        mode = probe.init_dpi_awareness()
    # Assert A
    assert mode == "Per-Monitor v1 (shcore.SetProcessDpiAwareness)"
    # Act subtest B: GetDpiForWindow=0 fallback
    with (
        mock.patch.object(probe.user32, "GetDpiForWindow", return_value=0, create=True),
        mock.patch.object(
            probe.user32, "GetDpiForSystem", return_value=96, create=True
        ),
    ):
        data = probe.measure_dpi(4242)
    # Assert B
    assert data["dpi_value"] == 96 and abs(data["scale_factor"] - 1.0) < 0.01


def test_t4_10_readme_updated_and_hint_present():
    # Arrange
    text = README.read_text(encoding="utf-8")
    section = text.split("probes/windows/bounds_and_dpi.py")[1].split("###")[0]
    # Act
    has_pending = "Status: PENDING" in section
    has_hint = bool(re.search(r"(?i)dpi.*verif|verif.*dpi", text))
    # Assert
    assert not has_pending, "README still PENDING"
    assert has_hint, "DPI verify hint missing"


def test_t4_11_probe_exit_codes_and_error_handling(capsys):
    # Arrange: success path with all axes mocked
    probe = _load_probe()
    fake_fixture = mock.MagicMock()
    fake_fixture.hwnd = 4242
    with (
        mock.patch.object(probe, "FixtureWindow", return_value=fake_fixture),
        mock.patch.object(
            probe,
            "measure_bounds",
            return_value={
                "client": (0, 0, 400, 300),
                "window": (0, 0, 416, 339),
                "decoration_dx": 16,
                "decoration_dy": 39,
                "verdict": "BOUNDS: GetClientRect / GetWindowRect -> OK (decoration delta: dx=16, dy=39)",
            },
        ),
        mock.patch.object(
            probe,
            "measure_roundtrip",
            return_value={
                "verdict": "COORDINATE_ROUNDTRIP: Client-to-screen-to-client via MapWindowPoints -> OK (delta 0 px, tolerance 0 px)"
            },
        ),
        mock.patch.object(
            probe,
            "measure_dpi",
            return_value={
                "dpi_value": 96,
                "scale_factor": 1.0,
                "verdict": "DPI_AWARENESS: GetDpiForWindow -> OK (DPI=96, scale=1.00x)",
            },
        ),
        mock.patch.object(
            probe,
            "measure_monitors",
            return_value={
                "status": "OK",
                "verdict": "MULTI_MONITOR: EnumDisplayMonitors -> OK (monitors=2)",
            },
        ),
    ):
        # Act
        code = probe.run_probe()
        out = capsys.readouterr()
    # Assert success
    assert code == 0
    assert "BOUNDS:" in out.out and "COORDINATE_ROUNDTRIP:" in out.out
    assert "DPI_AWARENESS:" in out.out and "MULTI_MONITOR:" in out.out
    assert "=== COORDINATE_CONVERSION_FINDINGS ===" in out.out
    fake_fixture.teardown.assert_called_once()
    # Arrange: failure path — axis raises
    fake_fixture2 = mock.MagicMock()
    fake_fixture2.hwnd = 4242
    with (
        mock.patch.object(probe, "FixtureWindow", return_value=fake_fixture2),
        mock.patch.object(probe, "measure_bounds", side_effect=OSError("boom")),
    ):
        # Act
        code = probe.run_probe()
        out = capsys.readouterr()
    # Assert failure
    assert code == 1
    assert "PROBE_FAILURE" in out.err
    fake_fixture2.teardown.assert_called_once()
