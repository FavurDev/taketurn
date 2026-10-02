"""Red-phase tests for strengthened PNG validation (Gauntlet 4a3c800c)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _load_validate():
    spec = importlib.util.spec_from_file_location(
        "capture_phase6_visual_proof", str(Path("tools/capture_phase6_visual_proof.py"))
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.validate_png_bytes


def _make_png(w: int, h: int, rgb_rows: list) -> bytes:
    from taketurn.window.models import CapturedImage
    from taketurn.window.png import encode_png

    bgra = bytearray()
    for row in rgb_rows:
        for r, g, b in row:
            bgra += bytes([b, g, r, 255])
    img = CapturedImage(
        width=w,
        height=h,
        stride=w * 4,
        pixel_format="BGRA32",
        pixels=bytes(bgra),
        backend="test",
        captured_at_ms=0,
        cost_ms=0.0,
    )
    return encode_png(img)


def test_validate_png_bytes_accepts_valid_image():
    # Arrange
    validate = _load_validate()
    rows = [[(255, 0, 0), (0, 255, 0)], [(0, 0, 255), (255, 255, 255)]]
    data = _make_png(2, 2, rows)
    # Act
    result = validate(data)
    # Assert
    assert result == (2, 2)


def test_validate_png_bytes_rejects_uniform_black():
    # Arrange
    validate = _load_validate()
    rows = [[(0, 0, 0), (0, 0, 0)], [(0, 0, 0), (0, 0, 0)]]
    data = _make_png(2, 2, rows)
    # Act / Assert
    with pytest.raises(ValueError, match="Uniform-color|Under-illuminated|Blank"):
        validate(data)


def test_validate_png_bytes_rejects_monochrome_color():
    # Arrange
    validate = _load_validate()
    rows = [[(255, 0, 0)] * 4 for _ in range(4)]
    data = _make_png(4, 4, rows)
    # Act / Assert
    with pytest.raises(ValueError, match="Uniform-color|monochromatic"):
        validate(data)


def _build_filtered_png(w: int, h: int, raw_rows: list[bytes], ftypes: list[int]) -> bytes:
    import struct
    import zlib

    raw = bytearray()
    for ftype, row in zip(ftypes, raw_rows):
        raw.append(ftype)
        raw.extend(row)

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        import binascii

        out = struct.pack(">I", len(payload)) + ctype + payload
        out += struct.pack(">I", binascii.crc32(ctype + payload) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw)))
        + chunk(b"IEND", b"")
    )


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _filter_row(raw: bytes, prev: bytes, ftype: int, bpp: int) -> bytes:
    out = bytearray(len(raw))
    for i in range(len(raw)):
        a = raw[i - bpp] if i >= bpp else 0
        b = prev[i]
        c = prev[i - bpp] if i >= bpp else 0
        if ftype == 0:
            out[i] = raw[i]
        elif ftype == 1:
            out[i] = (raw[i] - a) & 0xFF
        elif ftype == 2:
            out[i] = (raw[i] - b) & 0xFF
        elif ftype == 3:
            out[i] = (raw[i] - ((a + b) >> 1)) & 0xFF
        else:
            out[i] = (raw[i] - _paeth(a, b, c)) & 0xFF
    return bytes(out)


def test_validate_png_bytes_accepts_sub_filtered_lit_image():
    # Arrange
    import sys
    from pathlib import Path as _Path

    sys.path.insert(0, str(_Path(".").resolve()))
    validate = _load_validate()
    w, h, bpp = 4, 2, 3
    raw_rows = [
        bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255]),
        bytes([0, 255, 255, 255, 0, 255, 255, 255, 0, 10, 20, 30]),
    ]
    prev = bytes(w * bpp)
    filt_rows = []
    for row in raw_rows:
        filt_rows.append(_filter_row(row, prev, 1, bpp))
        prev = row
    data = _build_filtered_png(w, h, filt_rows, [1, 1])
    # Act
    result = validate(data)
    # Assert
    assert result == (w, h)


def test_validate_png_bytes_accepts_paeth_filtered_lit_image():
    # Arrange
    import sys
    from pathlib import Path as _Path

    sys.path.insert(0, str(_Path(".").resolve()))
    validate = _load_validate()
    w, h, bpp = 4, 2, 3
    raw_rows = [
        bytes([10, 200, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120]),
        bytes([130, 140, 150, 160, 170, 180, 190, 200, 210, 220, 230, 240]),
    ]
    prev = bytes(w * bpp)
    filt_rows = []
    for row in raw_rows:
        filt_rows.append(_filter_row(row, prev, 4, bpp))
        prev = row
    data = _build_filtered_png(w, h, filt_rows, [4, 4])
    # Act
    result = validate(data)
    # Assert
    assert result == (w, h)


def test_validate_png_bytes_rejects_filtered_uniform_image():
    # Arrange
    validate = _load_validate()
    w, h, bpp = 4, 4, 3
    raw_rows = [bytes([255, 0, 0] * w) for _ in range(h)]
    prev = bytes(w * bpp)
    filt_rows = []
    for row in raw_rows:
        filt_rows.append(_filter_row(row, prev, 1, bpp))
        prev = row
    data = _build_filtered_png(w, h, filt_rows, [1] * h)
    # Act / Assert
    with pytest.raises(ValueError, match="Uniform-color|monochromatic"):
        validate(data)
