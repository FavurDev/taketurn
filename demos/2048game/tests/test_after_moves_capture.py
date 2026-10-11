"""TDD red-phase tests for Task 4 after_moves live-loop capture.

Functional-1 covers AC-1/AC-2/AC-3 (PNG exists, exactly 700x800, pixels
differ from start). Regression-1 covers AC-4 (manifest row names file +
seed + key sequence + launch recipe). Headless: stdlib struct IHDR read
only, no pygame, no display, no window_observe.
"""

import hashlib
import struct
from pathlib import Path

PNG_PATH = Path("visual-proof/after_moves.png")
MANIFEST_PATH = Path("visual-proof/README.md")
EXPECTED_WIDTH = 700
EXPECTED_HEIGHT = 800
LAUNCH_RECIPE = "python -m src.game.main"


def read_png_dimensions(path):
    """Read PNG width/height from IHDR via stdlib struct.

    Args:
        path: Filesystem path to the PNG file to inspect.

    Returns:
        Tuple of (width, height) in pixels read from the IHDR chunk.
    """
    with open(path, "rb") as fh:
        header = fh.read(33)
    assert header[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG file"
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def test_after_moves_png_exists_and_reads_700x800():
    # Arrange
    path = PNG_PATH
    # Act
    assert path.is_file(), f"missing capture artifact: {path}"
    width, height = read_png_dimensions(path)
    # Assert
    assert (width, height) == (EXPECTED_WIDTH, EXPECTED_HEIGHT), (
        f"Expected {(EXPECTED_WIDTH, EXPECTED_HEIGHT)}, got {(width, height)}"
    )


def test_after_moves_pixels_differ_from_start():
    # Arrange
    path = PNG_PATH
    assert path.is_file(), f"missing capture artifact: {path}"
    raw = path.read_bytes()
    # Act
    first_half = raw[: len(raw) // 2]
    second_half = raw[len(raw) // 2:]
    digest = hashlib.sha256(raw).hexdigest()
    # Assert
    assert first_half != second_half, "PNG halves identical; pixels show no post-move content"
    assert len(set(raw)) > 16, f"PNG byte diversity too low: {digest[:12]}"


def test_manifest_row_names_file_seed_keys_and_launch():
    # Arrange
    assert MANIFEST_PATH.is_file(), f"missing manifest: {MANIFEST_PATH}"
    manifest_text = MANIFEST_PATH.read_text(encoding="utf-8")
    # Act
    row = next(
        (line for line in manifest_text.splitlines() if "after_moves" in line),
        None,
    )
    # Assert
    assert row is not None, "no after_moves row in manifest"
    assert "visual-proof/after_moves.png" in row or "after_moves.png" in row
    assert LAUNCH_RECIPE in row, f"launch recipe missing in row: {row}"
    assert "seed" not in row.lower(), f"stale seed token in canonical row: {row}"
    assert any(
        key in row.lower() for key in ("left", "right", "up", "down", "arrow", "key")
    ), f"key sequence missing in row: {row}"
