"""Red-phase headless test suite for the Linux bounds/scaling probe."""

# CHANGELOG:
# - Phase 1 Sprint 3 (2026-09-18): created headless suite for Linux bounds/scaling probe.

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "linux" / "bounds_and_scaling.py"

ALLOWED_TOP = {"sys", "os", "argparse", "re", "typing", "dataclasses", "math"}
FORBIDDEN = {
    "taketurn",
    "src",
    "pytest",
    "loguru",
    "enumerate_windows",
    "focus_and_input",
    "capture",
    "bounds_and_dpi",
}


def _load_probe():
    # Arrange helper: load standalone script; must fail red before implementation.
    spec = importlib.util.spec_from_file_location("bounds_and_scaling", str(PROBE))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_probe_imports_are_standalone_only():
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


class TestCoordinateRoundtrip:
    def test_coordinate_roundtrip_zero_tolerance(self):
        # Arrange
        probe = _load_probe()
        client_origin = probe.CoordinatePoint(150, 220)
        client_point = probe.CoordinatePoint(50, 50)
        # Act
        result = probe.calculate_roundtrip(client_point, client_origin, tolerance_px=0)
        # Assert
        assert result["status"] == "OK"
        assert result["total_delta"] == 0
        assert result["screen_point"] == probe.CoordinatePoint(200, 270)
        assert result["recovered_point"] == probe.CoordinatePoint(50, 50)
        assert "OK (delta 0 px, tolerance 0 px)" in result["verdict"]

    def test_coordinate_roundtrip_detects_delta_exceeding_tolerance(self):
        # Arrange
        probe = _load_probe()
        client_origin = probe.CoordinatePoint(100, 100)
        client_point = probe.CoordinatePoint(10, 20)
        # Act
        with mock.patch.object(
            probe, "convert_coordinates", wraps=probe.convert_coordinates
        ) as conv:

            def _distorted(cp, origin):
                real = conv(cp, origin)
                return probe.CoordinatePoint(real.x + 2, real.y)

            with mock.patch.object(
                probe, "convert_coordinates", side_effect=_distorted
            ):
                result = probe.calculate_roundtrip(
                    client_point, client_origin, tolerance_px=0
                )
        # Assert
        assert result["status"] == "FAIL"
        assert result["total_delta"] > 0
        assert "FAIL" in result["verdict"]


class TestVerdictDerivation:
    def test_session_type_detection_precedence(self):
        # Arrange
        probe = _load_probe()
        env_wayland = {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}
        env_x11 = {"DISPLAY": ":0"}
        env_headless = {}
        # Act
        res_wayland = probe.detect_session_type(env_wayland)
        res_x11 = probe.detect_session_type(env_x11)
        res_headless = probe.detect_session_type(env_headless)
        # Assert
        assert res_wayland == probe.SessionType.WAYLAND
        assert res_x11 == probe.SessionType.X11
        assert res_headless == probe.SessionType.HEADLESS

    def test_wayland_restrictions_verdict(self):
        # Arrange
        probe = _load_probe()
        session = probe.SessionType.WAYLAND
        # Act
        scale_res = probe.query_scaling_and_dpi(session)
        mon_res = probe.query_monitors(session)
        # Assert
        assert scale_res["status"] == "UNSUPPORTED"
        assert mon_res["status"] == "UNSUPPORTED"
        assert "UNSUPPORTED" in scale_res["verdict"]
        assert "UNSUPPORTED" in mon_res["verdict"]

    def test_headless_environment_limited_verdict(self):
        # Arrange
        probe = _load_probe()
        session = probe.SessionType.HEADLESS
        # Act
        scale_res = probe.query_scaling_and_dpi(session)
        mon_res = probe.query_monitors(session)
        # Assert
        assert scale_res["status"] == "ENVIRONMENT_LIMITED"
        assert mon_res["status"] == "ENVIRONMENT_LIMITED"
        assert "ENVIRONMENT_LIMITED" in scale_res["verdict"]
        assert "re-run" in scale_res["verdict"].lower()

    def test_x11_bounds_measurement_and_decoration_delta(self):
        # Arrange
        probe = _load_probe()
        fake_geom = mock.MagicMock(x=100, y=100, width=800, height=600)
        fake_win = mock.MagicMock()
        fake_win.get_geometry.return_value = fake_geom
        fake_win.get_full_property.return_value = mock.MagicMock(value=[10, 10, 30, 10])
        fake_dpy = mock.MagicMock()
        fake_dpy.create_resource_object.return_value = fake_win
        fake_display_mod = mock.MagicMock(Display=mock.MagicMock(return_value=fake_dpy))
        fake_xlib = mock.MagicMock()
        # Act
        with mock.patch.dict(
            "sys.modules", {"Xlib": fake_xlib, "Xlib.display": fake_display_mod}
        ):
            res = probe.measure_x11_bounds(window_id=12345, display_name=":0")
        # Assert
        assert res["status"] == "OK"
        assert res["decoration_dx"] == 20
        assert res["decoration_dy"] == 40
        assert res["client"].width == 800 and res["client"].height == 600
        assert res["window"].width == 820 and res["window"].height == 640
        assert "OK" in res["verdict"]


class TestArgumentValidation:
    def test_argument_validation_fail_fast_on_invalid_option(self):
        # Arrange
        probe = _load_probe()
        invalid_argv = ["--non-existent-option", "123"]
        # Act & Assert
        with pytest.raises(SystemExit) as exc:
            probe.parse_arguments(invalid_argv)
        assert exc.value.code == 2

    def test_argument_validation_negative_coordinates(self):
        # Arrange
        probe = _load_probe()
        negative_argv = ["--point-x", "-10"]
        # Act & Assert
        with pytest.raises(SystemExit) as exc:
            probe.parse_arguments(negative_argv)
        assert exc.value.code == 2


class TestVerdictSchemaRegexContract:
    def test_verdict_schema_regex_contract(self):
        # Arrange
        probe = _load_probe()
        lines = [
            "SESSION_DETECTION: EnvironmentVariables -> OK (session=X11)",
            probe.query_scaling_and_dpi(probe.SessionType.WAYLAND)["verdict"],
            probe.query_monitors(probe.SessionType.HEADLESS)["verdict"],
            probe.calculate_roundtrip(
                probe.CoordinatePoint(50, 50), probe.CoordinatePoint(150, 220)
            )["verdict"],
        ]
        patterns = [
            r"^SESSION_DETECTION: \w+ -> OK \(session=\w+\)$",
            r"^BOUNDS: [\w._/]+ -> (OK|UNSUPPORTED|ENVIRONMENT_LIMITED|FAIL) .*$",
            r"^COORDINATE_ROUNDTRIP: [\w._/]+ -> (OK|UNSUPPORTED|ENVIRONMENT_LIMITED|FAIL) .*$",
            r"^SCALING_FACTOR: [\w._/]+ -> (OK|UNSUPPORTED|ENVIRONMENT_LIMITED) .*$",
            r"^MULTI_MONITOR: [\w._/]+ -> (OK|UNSUPPORTED|ENVIRONMENT_LIMITED) .*$",
        ]
        # Act: validate each emitted line against one of the patterns
        # Assert
        for line in lines:
            assert any(
                re.match(p, line) for p in patterns
            ), f"line failed contract: {line}"

    def test_coordinate_conversion_findings_structure(self):
        # Arrange
        probe = _load_probe()
        findings_data = {
            "session_type": "X11",
            "dpi_value": 96,
            "scale_factor": 1.0,
            "client": probe.GeometryRect(100, 100, 800, 600),
            "window": probe.GeometryRect(90, 70, 820, 640),
            "dx": 20,
            "dy": 40,
            "monitor_status": "OK",
        }
        # Act
        block = probe.render_findings(findings_data)
        # Assert
        assert "=== COORDINATE_CONVERSION_FINDINGS ===" in block
        assert "======================================" in block
        assert "MAPPING_RULE: Screen_X = Client_X + ClientOrigin_Screen_X" in block
        assert "TOLERANCE_PX: 0" in block
