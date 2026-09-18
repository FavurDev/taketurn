"""Red-phase headless suite for the accelerated-capture probe (Sprint 2 Task 2)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "probes" / "windows" / "capture_accelerated.py"

WIDTH = 400
HEIGHT = 300


def _load_probe():
    # Arrange helper: load standalone probe script (ADR-013).
    if not PROBE.exists():
        raise FileNotFoundError(f"probe not yet implemented: {PROBE.as_posix()}")
    for mod in [
        m
        for m in sys.modules
        if m in ("capture_accelerated", "capture_accelerated_probe")
    ]:
        del sys.modules[mod]
    spec = importlib.util.spec_from_file_location("capture_accelerated", str(PROBE))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _bgra(r: int, g: int, b: int) -> bytes:
    return bytes((b, g, r, 255))


def _build_buffer(bottom_right: tuple[int, int, int] = (255, 255, 0)) -> bytes:
    # Arrange helper: synthesize 400x300 BGRA quadrants + white center.
    buf = bytearray(WIDTH * HEIGHT * 4)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if 180 <= x < 220 and 130 <= y < 170:
                rgb = (255, 255, 255)
            elif x < 200 and y < 150:
                rgb = (255, 0, 0)
            elif x >= 200 and y < 150:
                rgb = (0, 255, 0)
            elif x < 200 and y >= 150:
                rgb = (0, 0, 255)
            else:
                rgb = bottom_right
            off = (y * WIDTH + x) * 4
            buf[off] = rgb[2]
            buf[off + 1] = rgb[1]
            buf[off + 2] = rgb[0]
            buf[off + 3] = 255
    return bytes(buf)


def _expected_quadrants() -> dict:
    return {
        "top_left": (255, 0, 0),
        "top_right": (0, 255, 0),
        "bottom_left": (0, 0, 255),
        "bottom_right": (255, 255, 0),
        "center": (255, 255, 255),
    }


def test_is_black_frame_detects_all_zero_buffer():
    # Arrange
    probe = _load_probe()
    buffer = b"\x00" * (WIDTH * HEIGHT * 4)
    # Act
    result = probe.is_black_frame(buffer)
    # Assert
    assert result is True


def test_is_black_frame_rejects_non_zero_buffer():
    # Arrange
    probe = _load_probe()
    buffer = _build_buffer()
    # Act
    result = probe.is_black_frame(buffer)
    # Assert
    assert result is False


def test_is_stale_frame_identical_buffers():
    # Arrange
    probe = _load_probe()
    frame_a = _build_buffer()
    frame_b = bytes(frame_a)
    # Act
    result = probe.is_stale_frame(frame_a, frame_b)
    # Assert
    assert result is True


def test_is_stale_frame_different_buffers():
    # Arrange
    probe = _load_probe()
    frame_a = _build_buffer()
    frame_b = _build_buffer(bottom_right=(255, 0, 255))
    # Act
    result = probe.is_stale_frame(frame_a, frame_b)
    # Assert
    assert result is False


def test_verify_captured_pattern_matches_valid_quadrants():
    # Arrange
    probe = _load_probe()
    buffer = _build_buffer()
    # Act
    result = probe.verify_captured_pattern(buffer, WIDTH, HEIGHT, _expected_quadrants())
    # Assert
    assert result == (True, "ALL_QUADRANTS_AND_CENTER_MATCHED")


def test_verify_captured_pattern_rejects_corrupted_quadrant():
    # Arrange
    probe = _load_probe()
    buffer = _build_buffer(bottom_right=(255, 0, 255))
    # Act
    result = probe.verify_captured_pattern(buffer, WIDTH, HEIGHT, _expected_quadrants())
    # Assert
    assert result == (False, "QUADRANT_MISMATCH")


def test_calculate_timing_statistics_values():
    # Arrange
    probe = _load_probe()
    samples = [12.4, 15.2, 10.1, 14.8, 11.5, 25.0]
    # Act
    stats = probe.calculate_timing_statistics(samples)
    # Assert
    assert stats["min_ms"] == 10.1
    assert stats["max_ms"] == 25.0
    assert stats["median_ms"] == 13.6
    assert stats["samples_count"] == 6


def test_calculate_timing_statistics_empty_or_single():
    # Arrange
    probe = _load_probe()
    # Act
    stats = probe.calculate_timing_statistics([16.6])
    # Assert
    assert stats["min_ms"] == 16.6
    assert stats["median_ms"] == 16.6
    assert stats["max_ms"] == 16.6


def test_format_verdict_lines_includes_backend_cost_modality_and_caveat():
    # Arrange
    probe = _load_probe()
    backend_results = {
        "BitBlt": probe.CaptureResult(
            backend_name="BitBlt",
            success=False,
            status="BLACK_FRAME_REJECTED",
            width=WIDTH,
            height=HEIGHT,
            raw_bytes=b"",
            error_message="",
        ),
        "PrintWindow_PW_RENDERFULLCONTENT": probe.CaptureResult(
            backend_name="PrintWindow_PW_RENDERFULLCONTENT",
            success=True,
            status="VERIFIED",
            width=WIDTH,
            height=HEIGHT,
            raw_bytes=b"",
            error_message="",
        ),
        "Windows.Graphics.Capture": probe.CaptureResult(
            backend_name="Windows.Graphics.Capture",
            success=False,
            status="ENVIRONMENT_LIMITED",
            width=WIDTH,
            height=HEIGHT,
            raw_bytes=b"",
            error_message="",
        ),
    }
    timing_stats = {
        "min_ms": 8.2,
        "median_ms": 11.5,
        "max_ms": 18.0,
        "samples_count": 20,
    }
    # Act
    lines = probe.format_verdict_lines(
        backend_results,
        "PrintWindow_PW_RENDERFULLCONTENT",
        timing_stats,
        "interactive",
        ["GPU: NVIDIA RTX 4090", "Driver: 555.85"],
    )
    text = "\n".join(lines)
    # Assert
    assert re.search(r"CAPTURE_BACKEND: BitBlt -> BLACK_FRAME_REJECTED", text)
    assert re.search(r"CAPTURE_BACKEND: PrintWindow_PW_RENDERFULLCONTENT -> OK", text)
    assert re.search(r"WORKING_BACKEND: PrintWindow_PW_RENDERFULLCONTENT", text)
    assert re.search(
        r"CAPTURE_LATENCY_MS: min=8\.2 ms, median=11\.5 ms, max=18\.0 ms", text
    )
    assert re.search(r"EXECUTION_MODALITY: interactive", text)
    assert re.search(r"ENVIRONMENT_CAVEAT: GPU: NVIDIA RTX 4090", text)
    assert re.search(r"VERDICT: ALL_AXES_PASSED", text)


def test_format_verdict_lines_all_backends_negative_result():
    # Arrange
    probe = _load_probe()
    backend_results = {
        "BitBlt": probe.CaptureResult(
            backend_name="BitBlt",
            success=False,
            status="BLACK_FRAME_REJECTED",
            width=WIDTH,
            height=HEIGHT,
            raw_bytes=b"",
            error_message="",
        ),
        "PrintWindow_PW_RENDERFULLCONTENT": probe.CaptureResult(
            backend_name="PrintWindow_PW_RENDERFULLCONTENT",
            success=False,
            status="CALL_FAILED",
            width=WIDTH,
            height=HEIGHT,
            raw_bytes=b"",
            error_message="",
        ),
        "Windows.Graphics.Capture": probe.CaptureResult(
            backend_name="Windows.Graphics.Capture",
            success=False,
            status="UNSUPPORTED_OS_BUILD",
            width=WIDTH,
            height=HEIGHT,
            raw_bytes=b"",
            error_message="",
        ),
    }
    # Act
    lines = probe.format_verdict_lines(
        backend_results, "", {}, "detached", ["Headless CI runner"]
    )
    text = "\n".join(lines)
    # Assert
    assert "WORKING_BACKEND: NONE" in text
    assert "VERDICT: NEGATIVE_RESULT_RECORDED" in text


def test_format_fixture_line_never_ok_without_device():
    # Arrange
    probe = _load_probe()
    # Act
    no_device = probe.format_fixture_line(False, "NVIDIA GeForce RTX 4090", "555.85")
    with_device = probe.format_fixture_line(True, "NVIDIA GeForce RTX 4090", "555.85")
    # Assert
    assert "OK" not in no_device
    assert "ENVIRONMENT_LIMITED" in no_device
    assert "OK" in with_device
    assert "NVIDIA GeForce RTX 4090" in with_device
