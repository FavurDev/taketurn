"""Red-phase TDD suite for the PNG codec extraction (Phase 6 Sprint 3 Task 4, TD-403).

Covers the TDD Test Structure of the approved pseudocode: RGBA round-trip
byte-identity (1x1, non-square, multi-row), chunk-boundary edge cases
(framing/CRC, filter types 0-4, multi-IDAT), and rewiring verification
(spike_a_capture imports from _png_codec, no inline definitions remain).
Headless, deterministic, AAA-structured; no GUI, no network, no external I/O.

Red-phase expectation: collection fails because
probes/spikes/_png_codec.py does not exist yet.
"""

from __future__ import annotations

import ast
import binascii
import inspect
import struct
import zlib
from pathlib import Path

from probes.spikes._png_codec import _chunk, _chunks, _decode_png_rgba, _encode_png_rgba

CODEC_PATH = Path("probes/spikes/_png_codec.py")
HARNESS_PATH = Path("probes/spikes/spike_a_capture.py")


def _quadrant_buffer() -> bytes:
    # Arrange helper: 4x4 BGRA buffer with distinct quadrant colors.
    width, height = 4, 4
    quads = {
        "top_left": (255, 0, 0),
        "top_right": (0, 255, 0),
        "bottom_left": (0, 0, 255),
        "bottom_right": (255, 255, 0),
    }
    buf = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            rgb = (
                quads["top_left"]
                if x < 2 and y < 2
                else (
                    quads["top_right"]
                    if x >= 2 and y < 2
                    else (quads["bottom_left"] if x < 2 else quads["bottom_right"])
                )
            )
            off = (y * width + x) * 4
            buf[off] = rgb[2]
            buf[off + 1] = rgb[1]
            buf[off + 2] = rgb[0]
            buf[off + 3] = 255
    return bytes(buf)


def _paeth_predictor(a: int, b: int, c: int) -> int:
    # Arrange helper: PNG Paeth predictor used to build filtered scanlines.
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _build_filtered_png(width: int, height: int, rgba_rows: list[bytes], filter_type: int) -> bytes:
    # Arrange helper: build a PNG stream with the given filter applied to raw rows.
    channels = 4
    stride = width * channels
    raw = bytearray()
    prev = bytearray(stride)
    for row in rgba_rows:
        cur = bytearray(row)
        filt = bytearray(stride)
        for i in range(stride):
            a = cur[i - channels] if i >= channels else 0
            b = prev[i]
            c = prev[i - channels] if i >= channels else 0
            if filter_type == 0:
                filt[i] = cur[i]
            elif filter_type == 1:
                filt[i] = (cur[i] - a) & 255
            elif filter_type == 2:
                filt[i] = (cur[i] - b) & 255
            elif filter_type == 3:
                filt[i] = (cur[i] - ((a + b) >> 1)) & 255
            else:
                filt[i] = (cur[i] - _paeth_predictor(a, b, c)) & 255
        raw.append(filter_type)
        raw.extend(filt)
        prev = bytearray(cur)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _chunk(b"IEND", b"")
    )


def test_png_codec_helpers_exist_and_signatures() -> None:
    # Arrange
    import probes.spikes._png_codec as codec

    # Act
    sigs = {
        name: inspect.signature(getattr(codec, name))
        for name in ("_chunk", "_chunks", "_decode_png_rgba", "_encode_png_rgba")
    }
    # Assert
    for name in ("_chunk", "_chunks", "_decode_png_rgba", "_encode_png_rgba"):
        assert callable(getattr(codec, name)), name
    assert len(sigs["_chunk"].parameters) == 2
    assert len(sigs["_chunks"].parameters) == 1
    assert len(sigs["_decode_png_rgba"].parameters) == 1
    assert len(sigs["_encode_png_rgba"].parameters) == 3


def test_png_codec_stdlib_only_imports() -> None:
    # Arrange
    source = CODEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    # Assert
    assert roots <= {"binascii", "struct", "zlib"}, roots


def test_png_codec_round_trip_1x1() -> None:
    # Arrange
    pixels = bytes([120, 200, 50, 255])
    # Act
    png_data = _encode_png_rgba(pixels, 1, 1)
    decoded, w, h = _decode_png_rgba(png_data)
    # Assert
    assert (w, h) == (1, 1)
    assert decoded == pixels


def test_png_codec_round_trip_non_square() -> None:
    # Arrange
    width, height = 5, 3
    buf = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            off = (y * width + x) * 4
            buf[off] = (x * 17) % 256
            buf[off + 1] = (y * 41) % 256
            buf[off + 2] = ((x + y) * 29) % 256
            buf[off + 3] = 255
    pixels = bytes(buf)
    # Act
    png_data = _encode_png_rgba(pixels, width, height)
    decoded, w, h = _decode_png_rgba(png_data)
    # Assert
    assert (w, h) == (width, height)
    assert decoded == pixels


def test_png_codec_round_trip_multi_row() -> None:
    # Arrange
    pixels = _quadrant_buffer()
    # Act
    png_data = _encode_png_rgba(pixels, 4, 4)
    decoded, w, h = _decode_png_rgba(png_data)
    # Assert
    assert (w, h) == (4, 4)
    assert decoded == pixels


def test_png_codec_chunk_framing_and_crc() -> None:
    # Arrange
    ctype = b"IHDR"
    data = b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    # Act
    chunk_bytes = _chunk(ctype, data)
    # Assert
    assert chunk_bytes[0:4] == struct.pack(">I", 13)
    assert chunk_bytes[4:8] == b"IHDR"
    assert chunk_bytes[8 : 8 + 13] == data
    assert chunk_bytes[8 + 13 :] == struct.pack(">I", binascii.crc32(b"IHDR" + data) & 0xFFFFFFFF)
    assert len(chunk_bytes) == 4 + 4 + 13 + 4


def test_png_codec_defiltering_all_filter_types() -> None:
    # Arrange
    rgba_rows = [
        bytes([10, 20, 30, 255, 40, 50, 60, 255]),
        bytes([70, 80, 90, 255, 100, 110, 120, 255]),
    ]
    expected = bytes([30, 20, 10, 255, 60, 50, 40, 255, 90, 80, 70, 255, 120, 110, 100, 255])
    # Act + Assert
    for f in (0, 1, 2, 3, 4):
        png_stream = _build_filtered_png(2, 2, rgba_rows, f)
        decoded, w, h = _decode_png_rgba(png_stream)
        assert (w, h) == (2, 2), f
        assert decoded == expected, f


def test_png_codec_multi_idat_decompression() -> None:
    # Arrange
    pixels = _quadrant_buffer()
    png_data = _encode_png_rgba(pixels, 4, 4)
    parsed = _chunks(png_data)
    idat = b"".join(parsed[b"IDAT"])
    part1, part2, part3 = idat[:10], idat[10:20], idat[20:]
    ihdr = parsed[b"IHDR"][0]
    multi = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", part1)
        + _chunk(b"IDAT", part2)
        + _chunk(b"IDAT", part3)
        + _chunk(b"IEND", b"")
    )
    # Act
    reparsed = _chunks(multi)
    decoded, w, h = _decode_png_rgba(multi)
    # Assert
    assert len(reparsed[b"IDAT"]) == 3
    assert (w, h) == (4, 4)
    assert decoded == pixels


def test_spike_a_capture_imports_codec_no_inline() -> None:
    # Arrange
    source = HARNESS_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "probes.spikes._png_codec":
            imported.update(a.asname or a.name for a in node.names)
    defined = {
        n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    # Assert
    assert {"_chunk", "_chunks", "_decode_png_rgba", "_encode_png_rgba"} <= imported, imported
    assert not ({"_chunk", "_chunks", "_decode_png_rgba", "_encode_png_rgba"} & defined), defined


def test_spike_a_capture_reexports_codec_helpers() -> None:
    # Arrange
    import probes.spikes._png_codec as codec
    import probes.spikes.spike_a_capture as harness

    # Act
    pairs = [
        (getattr(harness, n), getattr(codec, n))
        for n in ("_encode_png_rgba", "_decode_png_rgba", "_chunk", "_chunks")
    ]
    # Assert
    for harness_fn, codec_fn in pairs:
        assert harness_fn is codec_fn
