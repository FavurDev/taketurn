"""Probe-internal shared PNG codec (Phase 6 Sprint 3 Task 4, TD-403).

Stdlib-only RGBA PNG encode/decode helpers extracted verbatim from
``probes/spikes/spike_a_capture.py``. No third-party imaging dependencies.

Public interface:
    _chunk, _chunks, _decode_png_rgba, _encode_png_rgba.

Re-exported by ``probes/spikes/spike_a_capture.py`` for backward compatibility.
"""

import binascii
import struct
import zlib


def _chunk(ctype: bytes, data: bytes) -> bytes:
    """Pack a single PNG chunk with length, type, payload, and CRC-32.

    Args:
        ctype: 4-byte chunk type (e.g. b"IHDR").
        data: Chunk payload bytes.

    Returns:
        Encoded chunk bytes.
    """
    return (
        struct.pack(">I", len(data))
        + ctype
        + data
        + struct.pack(">I", binascii.crc32(ctype + data) & 4294967295)
    )


def _chunks(data: bytes) -> dict[bytes, list[bytes]]:
    """Parse raw PNG bytes into a mapping of chunk type to payloads.

    Args:
        data: Raw PNG byte stream including the 8-byte signature.

    Returns:
        Mapping of chunk type to list of payload byte strings.
    """
    out: dict[bytes, list[bytes]] = {}
    pos = 8
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        ctype = data[pos + 4 : pos + 8]
        cdata = data[pos + 8 : pos + 8 + length]
        out.setdefault(ctype, []).append(cdata)
        pos += 8 + length + 4
    return out


def _decode_png_rgba(png_bytes: bytes) -> tuple[bytes, int, int]:
    """Decode a PNG (8-bit RGB/RGBA) to raw BGRA-ordered bytes using stdlib only.

    Name refers to the PNG RGB/RGBA color type; the returned buffer is
    BGRA-ordered to match verify_raw_pixels.

    Args:
        png_bytes: Encoded PNG bytes with 8-bit RGB or RGBA color type.

    Returns:
        Tuple of raw BGRA-ordered pixel bytes, image width, and image height.
    """
    chunks = _chunks(png_bytes)
    ihdr = chunks[b"IHDR"][0]
    width, height, depth, ctype, _, _, _ = struct.unpack(">IIBBBBB", ihdr)
    raw = zlib.decompress(b"".join(chunks[b"IDAT"]))
    channels = 4 if ctype == 6 else 3
    stride = width * channels
    pixels = bytearray(width * height * 4)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        f = raw[pos]
        pos += 1
        line = bytearray(raw[pos : pos + stride])
        pos += stride
        if f == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        for x in range(width):
            if channels == 4:
                r, g, b, a = line[x * 4], line[x * 4 + 1], line[x * 4 + 2], line[x * 4 + 3]
            else:
                r, g, b, a = line[x * 3], line[x * 3 + 1], line[x * 3 + 2], 255
            o = (y * width + x) * 4
            pixels[o] = b
            pixels[o + 1] = g
            pixels[o + 2] = r
            pixels[o + 3] = a
        prev = line
    return bytes(pixels), width, height


def _encode_png_rgba(pixels: bytes, width: int, height: int) -> bytes:
    """Encode raw BGRA bytes to a PNG using stdlib only.

    Name refers to the PNG RGBA color type written; the input buffer is
    BGRA-ordered to match verify_raw_pixels.

    Args:
        pixels: Raw BGRA-ordered pixel bytes (width * height * 4).
        width: Image width in pixels.
        height: Image height in pixels.

    Returns:
        Encoded PNG bytes.
    """
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):
            o = (y * width + x) * 4
            b, g, r, a = pixels[o], pixels[o + 1], pixels[o + 2], pixels[o + 3]
            raw.extend((r, g, b, a))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _chunk(b"IEND", b"")
    )
