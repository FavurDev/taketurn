"""Deterministic PNG and WebP container fixture builders for PR-6 scanner tests."""

from __future__ import annotations

import importlib
import struct
import zlib

# Built by concatenation (26 + 17 = 43 chars) so scanning this source file does not self-hit.
PNG_TEXT_CHUNK_TOKEN = "TTSCANPNGFIXTURE0123456789" + "abcdefghijklmnopq"

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Encode a single PNG chunk with length, type, payload, and CRC-32."""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def build_png_text_chunk(token: str | None = None) -> bytes:
    """Build a minimal valid PNG carrying ``token=<value>`` in a ``tEXt`` chunk.

    Args:
        token: Optional token string; defaults to ``PNG_TEXT_CHUNK_TOKEN``.

    Returns:
        Raw PNG bytes with a ``tEXt`` metadata chunk containing the token.
    """
    value = token if token is not None else PNG_TEXT_CHUNK_TOKEN
    scan_precision = importlib.import_module("harness.scan_precision")
    return scan_precision.build_png_with_text_chunk("Comment", "token=" + value)


def build_webp_xmp_chunk(token: str | None = None) -> bytes:
    """Build a minimal valid WebP carrying ``token=<value>`` in an ``XMP `` chunk.

    Args:
        token: Optional token string; defaults to ``PNG_TEXT_CHUNK_TOKEN``.

    Returns:
        Raw WebP bytes with an ``XMP `` metadata chunk containing the token.
    """
    value = token if token is not None else PNG_TEXT_CHUNK_TOKEN
    scan_precision = importlib.import_module("harness.scan_precision")
    return scan_precision.build_webp_with_xmp_chunk("token=" + value)


def build_png_without_text_chunks() -> bytes:
    """Build a valid 1x1 RGB PNG containing only IHDR, IDAT, and IEND chunks.

    Returns:
        Raw PNG bytes with no ``tEXt``, ``iTXt``, or ``zTXt`` metadata chunks.
    """
    ihdr_data = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat_data = zlib.compress(b"\x00\xab\xcd\xef")
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr_data)
        + _png_chunk(b"IDAT", idat_data)
        + _png_chunk(b"IEND", b"")
    )
