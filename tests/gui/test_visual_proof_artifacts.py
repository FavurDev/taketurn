"""Visual-proof artifact generation tests (Sprint 4 remediation, TEST 4..6). RED phase."""

# CHANGELOG:
# - Phase 3 Sprint 4 remediation: new artifact regression tests (TEST 4/5/6).

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from tests.gui._require_desktop import _require_windows_interactive_desktop

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_ihdr_width(raw: bytes) -> int:
    length = struct.unpack(">I", raw[8:12])[0]
    ctype = raw[12:16]
    assert ctype == b"IHDR", f"First chunk must be IHDR, got {ctype!r}"
    width = struct.unpack(">I", raw[16:20])[0]
    assert length == 13
    return width


@pytest.mark.gui
@pytest.mark.windows
def test_capture_side_by_side_artifact_generation(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    from tools.capture_sprint4_visual_proof import capture_side_by_side_artifact

    output = Path("visual-proof/phase-3-sprint-4/side-by-side-observation.png")
    # Act
    capture_side_by_side_artifact(str(output), tmp_path)
    # Assert
    assert output.exists(), f"Artifact missing at {output}"
    raw = output.read_bytes()
    assert len(raw) > 10_000, f"Artifact too small: {len(raw)} bytes"
    assert raw[:8] == _PNG_SIGNATURE, "Missing PNG signature"
    assert _read_ihdr_width(raw) >= 600, "Composite width must be >= 600px"
    idat = zlib.decompress(raw[raw.index(b"IDAT") + 8 : raw.index(b"IEND") - 4])
    assert any(b != 0 for b in idat), "Pixel data must be non-zero"


@pytest.mark.gui
@pytest.mark.windows
def test_capture_d3d_refusal_artifact_generation(tmp_path) -> None:
    # Arrange
    _require_windows_interactive_desktop()
    from tools.capture_sprint4_visual_proof import capture_d3d_refusal_artifact

    output = Path("visual-proof/phase-3-sprint-4/d3d-refusal.png")
    # Act
    refusal_text = capture_d3d_refusal_artifact(str(output), tmp_path)
    # Assert
    assert output.exists(), f"Artifact missing at {output}"
    raw = output.read_bytes()
    assert len(raw) > 1_000, f"Artifact too small: {len(raw)} bytes"
    assert raw[:8] == _PNG_SIGNATURE, "Missing PNG signature"
    assert "capture_accelerated" in refusal_text, "Refusal text must name capture_accelerated"


def test_bitmap_font_ascii_rasterization() -> None:
    # Arrange
    from tools.capture_sprint4_visual_proof import draw_text

    width, height = 100, 20
    background = (30, 30, 30, 255)
    canvas = bytearray(background * (width * height))
    # Act
    draw_text(canvas, width * 4, 0, 0, "TEST-123", (255, 255, 255, 255))
    # Assert
    white = sum(
        1 for i in range(0, len(canvas), 4) if tuple(canvas[i : i + 4]) == (255, 255, 255, 255)
    )
    assert white >= 100, f"Expected >=100 white pixels, got {white}"
    assert tuple(canvas[0:4]) != background or white >= 100
    assert tuple(canvas[-4:]) == background, "Unrendered region must stay background"
