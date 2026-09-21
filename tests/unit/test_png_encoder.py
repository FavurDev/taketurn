"""Green-phase unit tests for the stdlib PNG encoder (Phase 3 Sprint 3 Tasks 8/9).

Covers signature/chunk layout, CRC32, stdlib-only imports, channel order,
stride handling, filter bytes, malformed input rejection, round-trip
fidelity (UT-3.17), single-pixel edge case, and the globals audit.

Precondition: tests run with the repository root as the working directory,
so relative source paths such as src/taketurn/window/png.py resolve.
"""

from __future__ import annotations

import ast
import struct
import zlib
from pathlib import Path

import pytest
from tests.unit.test_no_globals_audit import scan_file

from taketurn.window.models import CapturedImage
from taketurn.window.png import encode_png


def decode_png_to_raw(png_bytes: bytes) -> tuple[int, int, bytes]:
    """Decode PNG bytes with pure stdlib and return raw RGBA pixels.

    Args:
        png_bytes: Complete PNG file bytes starting with the 8-byte signature.

    Returns:
        Tuple of (width, height, raw RGBA pixel bytes without filter bytes).

    Raises:
        AssertionError: If the signature, IHDR header, CRC32, or filter bytes
            do not match the expected encoder output.
    """
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    width = 0
    height = 0
    compressed = bytearray()
    while True:
        length = struct.unpack(">I", png_bytes[offset : offset + 4])[0]
        chunk_type = png_bytes[offset + 4 : offset + 8]
        chunk_data = png_bytes[offset + 8 : offset + 8 + length]
        stored_crc = struct.unpack(">I", png_bytes[offset + 8 + length : offset + 12 + length])[0]
        assert stored_crc == (zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF)
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, inter = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            assert (bit_depth, color_type, comp, filt, inter) == (8, 6, 0, 0, 0)
        elif chunk_type == b"IDAT":
            compressed.extend(chunk_data)
        elif chunk_type == b"IEND":
            assert length == 0
            break
        offset += 12 + length
    raw = zlib.decompress(bytes(compressed))
    rows = bytearray()
    pos = 0
    for _ in range(height):
        assert raw[pos] == 0
        rows.extend(raw[pos + 1 : pos + 1 + width * 4])
        pos += 1 + width * 4
    return width, height, bytes(rows)


def test_png_signature_and_chunks_structure() -> None:
    # Arrange
    image = CapturedImage(
        width=2,
        height=2,
        stride=8,
        pixel_format="RGBA32",
        pixels=b"\xff\x00\x00\xff" * 4,
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    # Act
    result_bytes = encode_png(image)
    # Assert
    assert result_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    length = struct.unpack(">I", result_bytes[8:12])[0]
    assert result_bytes[12:16] == b"IHDR"
    assert length == 13
    unpacked = struct.unpack(">IIBBBBB", result_bytes[16:29])
    assert unpacked == (2, 2, 8, 6, 0, 0, 0)
    assert b"IDAT" in result_bytes
    idat_pos = result_bytes.index(b"IDAT")
    idat_len = struct.unpack(">I", result_bytes[idat_pos - 4 : idat_pos])[0]
    assert idat_len > 0
    assert result_bytes[-12:-8] == b"\x00\x00\x00\x00"
    assert result_bytes[-8:-4] == b"IEND"


def test_chunk_crc32_correctness() -> None:
    # Arrange
    image = CapturedImage(
        width=3,
        height=3,
        stride=12,
        pixel_format="RGBA32",
        pixels=b"\x01\x02\x03\xff" * 9,
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    # Act
    png_bytes = encode_png(image)
    # Assert
    offset = 8
    seen = []
    while offset < len(png_bytes):
        length = struct.unpack(">I", png_bytes[offset : offset + 4])[0]
        chunk_type = png_bytes[offset + 4 : offset + 8]
        chunk_data = png_bytes[offset + 8 : offset + 8 + length]
        stored_crc = struct.unpack(">I", png_bytes[offset + 8 + length : offset + 12 + length])[0]
        expected_crc = zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
        assert stored_crc == expected_crc
        seen.append(chunk_type)
        offset += 12 + length
        if chunk_type == b"IEND":
            break
    assert seen == [b"IHDR", b"IDAT", b"IEND"]


def test_stdlib_only_ast_guard() -> None:
    # Arrange
    source = Path("src/taketurn/window/png.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append((node.module or "").split(".")[0])
    # Assert
    allowed = ("zlib", "struct", "typing", "taketurn", "__future__")
    for name in imported:
        assert name in allowed, f"forbidden import: {name}"
    for banned in ("PIL", "numpy", "cv2"):
        assert banned not in imported


def test_pixel_format_channel_ordering_bgra_and_rgba() -> None:
    # Arrange
    bgra_image = CapturedImage(
        width=1,
        height=1,
        stride=4,
        pixel_format="BGRA32",
        pixels=b"\x00\x00\xff\xff",
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    rgba_image = CapturedImage(
        width=1,
        height=1,
        stride=4,
        pixel_format="RGBA32",
        pixels=b"\xff\x00\x00\xff",
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    # Act
    bgra_png = encode_png(bgra_image)
    rgba_png = encode_png(rgba_image)
    _, _, decoded_bgra = decode_png_to_raw(bgra_png)
    _, _, decoded_rgba = decode_png_to_raw(rgba_png)
    # Assert
    assert decoded_bgra == b"\xff\x00\x00\xff"
    assert decoded_rgba == b"\xff\x00\x00\xff"


def test_non_trivial_stride_handling() -> None:
    # Arrange
    row0 = b"\x00\xff\x00\xff\x00\xff\x00\xff" + b"\xaa\xaa\xaa\xaa"
    row1 = b"\x00\x00\xff\xff\x00\x00\xff\xff" + b"\xaa\xaa\xaa\xaa"
    image = CapturedImage(
        width=2,
        height=2,
        stride=12,
        pixel_format="RGBA32",
        pixels=row0 + row1,
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    # Act
    png_bytes = encode_png(image)
    # Assert
    _, _, decoded = decode_png_to_raw(png_bytes)
    assert len(decoded) == 16
    assert decoded[:8] == b"\x00\xff\x00\xff\x00\xff\x00\xff"
    assert decoded[8:] == b"\x00\x00\xff\xff\x00\x00\xff\xff"
    assert b"\xaa" not in decoded


def test_scanline_filter_byte_none() -> None:
    # Arrange
    image = CapturedImage(
        width=4,
        height=3,
        stride=16,
        pixel_format="RGBA32",
        pixels=b"\x10\x20\x30\xff" * 12,
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    # Act
    png_bytes = encode_png(image)
    idat_pos = png_bytes.index(b"IDAT")
    idat_len = struct.unpack(">I", png_bytes[idat_pos - 4 : idat_pos])[0]
    idat_data = png_bytes[idat_pos + 4 : idat_pos + 4 + idat_len]
    raw_scanlines = zlib.decompress(idat_data)
    # Assert
    assert len(raw_scanlines) == 3 * (1 + 16) == 51
    assert raw_scanlines[0] == 0x00
    assert raw_scanlines[17] == 0x00
    assert raw_scanlines[34] == 0x00


def test_malformed_input_rejection() -> None:
    # Arrange
    cases = []
    cases.append(lambda: encode_png(None))  # type: ignore[arg-type]
    cases.append(lambda: encode_png({"width": 1}))  # type: ignore[arg-type]
    # Act & Assert
    for call in cases:
        with pytest.raises(ValueError):
            call()
    with pytest.raises(ValueError):
        CapturedImage(
            width=0,
            height=10,
            stride=4,
            pixel_format="RGBA32",
            pixels=b"\x00" * 40,
            backend="fake",
            captured_at_ms=1,
            cost_ms=0.1,
        )
    narrow = CapturedImage(
        width=2,
        height=2,
        stride=2,
        pixel_format="RGBA32",
        pixels=b"\x00" * 4,
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    with pytest.raises(ValueError):
        encode_png(narrow)
    with pytest.raises(ValueError):
        CapturedImage(
            width=2,
            height=2,
            stride=8,
            pixel_format="RGB24",  # type: ignore[arg-type]
            pixels=b"\x00" * 16,
            backend="fake",
            captured_at_ms=1,
            cost_ms=0.1,
        )
    with pytest.raises(ValueError):
        CapturedImage(
            width=2,
            height=2,
            stride=8,
            pixel_format="RGBA32",
            pixels=b"\x00" * 15,
            backend="fake",
            captured_at_ms=1,
            cost_ms=0.1,
        )


def test_known_pattern_round_trip_fidelity_ut_3_17() -> None:
    # Arrange
    rgba_parts = bytearray()
    for y in range(16):
        for x in range(16):
            rgba_parts.extend(bytes([(x * 16) % 256, (y * 16) % 256, (x + y) * 8 % 256, 255]))
    expected = bytes(rgba_parts)
    bgra_parts = bytearray()
    pad = b"\x00" * 8
    for y in range(16):
        for x in range(16):
            r = (x * 16) % 256
            g = (y * 16) % 256
            b = (x + y) * 8 % 256
            bgra_parts.extend(bytes([b, g, r, 255]))
        bgra_parts.extend(pad)
    rgba_image = CapturedImage(
        width=16,
        height=16,
        stride=64,
        pixel_format="RGBA32",
        pixels=expected,
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    bgra_image = CapturedImage(
        width=16,
        height=16,
        stride=72,
        pixel_format="BGRA32",
        pixels=bytes(bgra_parts),
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    # Act
    png_rgba = encode_png(rgba_image)
    png_bgra = encode_png(bgra_image)
    w1, h1, decoded_rgba = decode_png_to_raw(png_rgba)
    w2, h2, decoded_bgra = decode_png_to_raw(png_bgra)
    # Assert
    assert (w1, h1) == (16, 16)
    assert decoded_rgba == expected
    assert (w2, h2) == (16, 16)
    assert decoded_bgra == expected


def test_single_pixel_round_trip() -> None:
    # Arrange
    image = CapturedImage(
        width=1,
        height=1,
        stride=4,
        pixel_format="RGBA32",
        pixels=b"\x12\x34\x56\x78",
        backend="fake",
        captured_at_ms=1,
        cost_ms=0.1,
    )
    # Act
    png_bytes = encode_png(image)
    w, h, decoded = decode_png_to_raw(png_bytes)
    # Assert
    assert (w, h) == (1, 1)
    assert decoded == b"\x12\x34\x56\x78"


def test_no_mutable_globals_audit() -> None:
    # Arrange
    target = Path("src/taketurn/window/png.py")
    root = Path("src/taketurn")
    # Act
    violations = scan_file(target, root)
    # Assert
    assert violations == []


def _make_bypass_image(**overrides: object) -> CapturedImage:
    # Arrange helper: bypass frozen validation to reach encode_png guards.
    base: dict[str, object] = {
        "width": 2,
        "height": 2,
        "stride": 8,
        "pixel_format": "RGBA32",
        "pixels": b"\x01\x02\x03\x04" * 4,
        "backend": "fake",
        "captured_at_ms": 1,
        "cost_ms": 0.1,
    }
    base.update(overrides)
    image = object.__new__(CapturedImage)
    for key, value in base.items():
        object.__setattr__(image, key, value)
    return image


def test_create_chunk_rejects_non_four_byte_type() -> None:
    # Arrange
    from taketurn.window.png import _create_chunk

    # Act / Assert
    with pytest.raises(ValueError, match="exactly 4 bytes"):
        _create_chunk(b"ABC", b"data")
    # Act / Assert
    with pytest.raises(ValueError, match="exactly 4 bytes"):
        _create_chunk(b"ABCDE", b"data")


def test_encode_png_rejects_non_captured_image() -> None:
    # Arrange
    candidate = object()
    # Act / Assert
    with pytest.raises(ValueError, match="CapturedImage"):
        encode_png(candidate)  # type: ignore[arg-type]


def test_encode_png_rejects_non_positive_dimensions_via_bypass() -> None:
    # Arrange
    zero_width = _make_bypass_image(width=0, stride=8, pixels=b"\x00" * 16)
    zero_height = _make_bypass_image(height=0, stride=8, pixels=b"")
    # Act / Assert
    with pytest.raises(ValueError, match="positive"):
        encode_png(zero_width)
    # Act / Assert
    with pytest.raises(ValueError, match="positive"):
        encode_png(zero_height)


def test_encode_png_rejects_bad_stride_via_bypass() -> None:
    # Arrange
    zero_stride = _make_bypass_image(stride=0, pixels=b"\x00" * 16)
    narrow_stride = _make_bypass_image(stride=4, pixels=b"\x00" * 8)
    # Act / Assert
    with pytest.raises(ValueError, match="stride must be positive"):
        encode_png(zero_stride)
    # Act / Assert
    with pytest.raises(ValueError, match="at least width"):
        encode_png(narrow_stride)


def test_encode_png_rejects_bad_pixel_format_and_buffer_via_bypass() -> None:
    # Arrange
    bad_format = _make_bypass_image(pixel_format="RGB24")
    bad_buffer = _make_bypass_image(pixels=b"\x00" * 4)
    # Act / Assert
    with pytest.raises(ValueError, match="pixel_format"):
        encode_png(bad_format)
    # Act / Assert
    with pytest.raises(ValueError, match="stride \\* height"):
        encode_png(bad_buffer)
