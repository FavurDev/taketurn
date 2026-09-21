"""Stdlib-only PNG encoder (Phase 3 Sprint 3 Task 8)."""

# CHANGELOG:
# - Phase 3 Sprint 3 Task 6 (9a255eb): Created stdlib-only PNG encoder
#   (zlib/struct, ADR-307) with encode/decode round-trip suite (UT-3.17).

from __future__ import annotations

import struct
import zlib

from taketurn.window.models import CapturedImage

_PNG_SIGNATURE: bytes = b"\x89PNG\r\n\x1a\n"
_IHDR_TYPE: bytes = b"IHDR"
_IDAT_TYPE: bytes = b"IDAT"
_IEND_TYPE: bytes = b"IEND"
_ROW_BYTES: int = 4


def _create_chunk(chunk_type: bytes, chunk_data: bytes) -> bytes:
    """Pack length, chunk type, chunk data, and CRC32 into a PNG chunk.

    Args:
        chunk_type: 4-byte ASCII chunk tag (e.g. b"IHDR", b"IDAT", b"IEND").
        chunk_data: Byte payload for the chunk.

    Returns:
        Packed chunk [length: 4B BE][type: 4B][data: N bytes][CRC32: 4B BE].

    Raises:
        ValueError: If chunk_type is not exactly 4 bytes.
    """
    if len(chunk_type) != 4:
        raise ValueError("chunk_type must be exactly 4 bytes")
    data_length = len(chunk_data)
    length_bytes = struct.pack(">I", data_length)
    crc_target = chunk_type + chunk_data
    crc_val = zlib.crc32(crc_target) & 0xFFFFFFFF
    crc_bytes = struct.pack(">I", crc_val)
    return length_bytes + chunk_type + chunk_data + crc_bytes


def encode_png(image: CapturedImage) -> bytes:
    """Encode a CapturedImage into a standard PNG byte stream.

    Args:
        image: CapturedImage with width, height, stride, pixel_format, and pixels.

    Returns:
        Standards-compliant PNG byte stream (signature, IHDR, IDAT, IEND).

    Raises:
        ValueError: If image parameters or buffer sizes are invalid.
    """
    if not isinstance(image, CapturedImage):
        raise ValueError("image must be an instance of CapturedImage")
    width = image.width
    height = image.height
    stride = image.stride
    pixel_format = image.pixel_format
    pixels = image.pixels
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    if stride <= 0:
        raise ValueError("stride must be positive")
    if stride < width * _ROW_BYTES:
        raise ValueError("stride must be at least width * 4")
    if pixel_format not in ("BGRA32", "RGBA32"):
        raise ValueError("pixel_format must be BGRA32 or RGBA32")
    if len(pixels) != stride * height:
        raise ValueError("pixels buffer length must equal stride * height")

    scanline_buffer = bytearray()
    row_len = width * _ROW_BYTES
    for y in range(height):
        row_start = y * stride
        row_end = row_start + row_len
        row_slice = pixels[row_start:row_end]
        scanline_buffer.append(0x00)
        if pixel_format == "RGBA32":
            scanline_buffer.extend(row_slice)
        else:
            converted_row = bytearray(row_len)
            for p in range(width):
                px_offset = p * _ROW_BYTES
                converted_row[px_offset + 0] = row_slice[px_offset + 2]
                converted_row[px_offset + 1] = row_slice[px_offset + 1]
                converted_row[px_offset + 2] = row_slice[px_offset + 0]
                converted_row[px_offset + 3] = row_slice[px_offset + 3]
            scanline_buffer.extend(converted_row)

    deflated_idat_data = zlib.compress(bytes(scanline_buffer), 6)
    png_signature = _PNG_SIGNATURE
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    ihdr_chunk = _create_chunk(_IHDR_TYPE, ihdr_data)
    idat_chunk = _create_chunk(_IDAT_TYPE, deflated_idat_data)
    iend_chunk = _create_chunk(_IEND_TYPE, b"")
    return png_signature + ihdr_chunk + idat_chunk + iend_chunk
