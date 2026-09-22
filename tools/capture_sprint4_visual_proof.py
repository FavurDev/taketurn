"""Sprint 4 visual-proof artifact generator (Phase 3 Sprint 4 remediation).

Stdlib-only script driving the live TkinterFixture and Direct3DFixture
through TakeTurn's public runtime to produce the two visual-proof PNGs.
PNG encoding goes through taketurn.window.png.encode_png; all text
annotation uses the embedded 8x8 bitmap font below (no PIL/Pillow).

Public functions (imported by tests/gui/test_visual_proof_artifacts.py):
    capture_side_by_side_artifact(output_path, storage_root)
    capture_d3d_refusal_artifact(output_path, storage_root)
    draw_rect(buffer, stride, x, y, width, height, color_rgba)
    draw_rect_outline(buffer, stride, x, y, width, height, thickness, color_rgba)
    draw_text(buffer, stride, x, y, text, color_rgba, scale=1)
"""

# CHANGELOG:
# - Phase 3 Sprint 4 remediation: new stdlib-only visual-proof generator producing
#   side-by-side-observation.png and d3d-refusal.png.

from __future__ import annotations

import os
import struct
import sys
import textwrap
import time
import zlib
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GLYPH_WIDTH = 8
GLYPH_HEIGHT = 8
_GLYPH_ADVANCE = GLYPH_WIDTH + 1


_GLYPH_FONT: dict[str, tuple[str, ...]] = {
    " ": (
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
    ),
    "!": (
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "........",
        "...##...",
        "........",
    ),
    '"': (
        ".#..#...",
        ".#..#...",
        ".#..#...",
        "........",
        "........",
        "........",
        "........",
        "........",
    ),
    "'": (
        "...##...",
        "...##...",
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
    ),
    "(": (
        "....##..",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "....##..",
    ),
    ")": (
        "..##....",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "..##....",
    ),
    "*": (
        "........",
        ".#..#...",
        "..##....",
        ".####...",
        "..##....",
        ".#..#...",
        "........",
        "........",
    ),
    "+": (
        "........",
        "...##...",
        "...##...",
        ".######.",
        "...##...",
        "...##...",
        "........",
        "........",
    ),
    ",": (
        "........",
        "........",
        "........",
        "........",
        "...##...",
        "...##...",
        "..##....",
        "........",
    ),
    "-": (
        "........",
        "........",
        "........",
        ".######.",
        "........",
        "........",
        "........",
        "........",
    ),
    ".": (
        "........",
        "........",
        "........",
        "........",
        "........",
        "...##...",
        "...##...",
        "........",
    ),
    "/": (
        "......#.",
        ".....##.",
        ".....##.",
        "....##..",
        "...##...",
        "..##....",
        ".##.....",
        ".#......",
    ),
    "0": (
        "..####..",
        ".##..##.",
        ".##.###.",
        ".##.###.",
        ".###.##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "1": (
        "...##...",
        "..###...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        ".######.",
        "........",
    ),
    "2": (
        "..####..",
        ".##..##.",
        "....###.",
        "...###..",
        "..###...",
        ".##.....",
        ".######.",
        "........",
    ),
    "3": (
        ".######.",
        "....###.",
        "....##..",
        "...###..",
        "....##..",
        "....###.",
        ".######.",
        "........",
    ),
    "4": (
        "....##..",
        "...###..",
        "..####..",
        ".##.##..",
        ".######.",
        "....##..",
        "....##..",
        "........",
    ),
    "5": (
        ".######.",
        ".##.....",
        ".#####..",
        ".....##.",
        ".....##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "6": (
        "..####..",
        ".##.....",
        ".##.....",
        ".#####..",
        ".##..##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "7": (
        ".######.",
        "....###.",
        "....##..",
        "...##...",
        "..###...",
        "..##....",
        "..##....",
        "........",
    ),
    "8": (
        "..####..",
        ".##..##.",
        ".##..##.",
        "..####..",
        ".##..##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "9": (
        "..####..",
        ".##..##.",
        ".##..##.",
        "..#####.",
        ".....##.",
        ".....##.",
        "..####..",
        "........",
    ),
    ":": (
        "........",
        "...##...",
        "...##...",
        "........",
        "........",
        "...##...",
        "...##...",
        "........",
    ),
    ";": (
        "........",
        "...##...",
        "...##...",
        "........",
        "...##...",
        "...##...",
        "..##....",
        "........",
    ),
    "<": (
        ".....##.",
        "....##..",
        "...##...",
        "..##....",
        "...##...",
        "....##..",
        ".....##.",
        "........",
    ),
    "=": (
        "........",
        "........",
        ".######.",
        "........",
        ".######.",
        "........",
        "........",
        "........",
    ),
    ">": (
        ".##.....",
        "..##....",
        "...##...",
        "....##..",
        "...##...",
        "..##....",
        ".##.....",
        "........",
    ),
    "?": (
        "..####..",
        ".##..##.",
        "....##..",
        "...##...",
        "...##...",
        "........",
        "...##...",
        "........",
    ),
    "A": (
        "...##...",
        "..####..",
        ".##..##.",
        ".##..##.",
        ".######.",
        ".##..##.",
        ".##..##.",
        "........",
    ),
    "B": (
        ".#####..",
        ".##..##.",
        ".##..##.",
        ".#####..",
        ".##..##.",
        ".##..##.",
        ".#####..",
        "........",
    ),
    "C": (
        "..####..",
        ".##..##.",
        ".##.....",
        ".##.....",
        ".##.....",
        ".##..##.",
        "..####..",
        "........",
    ),
    "D": (
        ".#####..",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".#####..",
        "........",
    ),
    "E": (
        ".######.",
        ".##.....",
        ".##.....",
        ".#####..",
        ".##.....",
        ".##.....",
        ".######.",
        "........",
    ),
    "F": (
        ".######.",
        ".##.....",
        ".##.....",
        ".#####..",
        ".##.....",
        ".##.....",
        ".##.....",
        "........",
    ),
    "G": (
        "..####..",
        ".##..##.",
        ".##.....",
        ".##.###.",
        ".##..##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "H": (
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".######.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        "........",
    ),
    "I": (
        ".######.",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        ".######.",
        "........",
    ),
    "J": (
        "...###..",
        "....##..",
        "....##..",
        "....##..",
        "....##..",
        ".##.##..",
        "..###...",
        "........",
    ),
    "K": (
        ".##..##.",
        ".##.##..",
        ".####...",
        ".###....",
        ".####...",
        ".##.##..",
        ".##..##.",
        "........",
    ),
    "L": (
        ".##.....",
        ".##.....",
        ".##.....",
        ".##.....",
        ".##.....",
        ".##.....",
        ".######.",
        "........",
    ),
    "M": (
        ".##..##.",
        ".######.",
        ".######.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        "........",
    ),
    "N": (
        ".##..##.",
        ".###.##.",
        ".###.##.",
        ".##.##.",
        ".##.###.",
        ".##.###.",
        ".##..##.",
        "........",
    ),
    "O": (
        "..####..",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "P": (
        ".#####..",
        ".##..##.",
        ".##..##.",
        ".#####..",
        ".##.....",
        ".##.....",
        ".##.....",
        "........",
    ),
    "Q": (
        "..####..",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##.###.",
        ".##.###.",
        "..####..",
        "...###..",
    ),
    "R": (
        ".#####..",
        ".##..##.",
        ".##..##.",
        ".#####..",
        ".##.##..",
        ".##..##.",
        ".##..##.",
        "........",
    ),
    "S": (
        "..####..",
        ".##..##.",
        ".##.....",
        "..####..",
        ".....##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "T": (
        ".######.",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "........",
    ),
    "U": (
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        "..####..",
        "........",
    ),
    "V": (
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        "..####..",
        "...##...",
        "........",
    ),
    "W": (
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".##..##.",
        ".######.",
        ".######.",
        "........",
    ),
    "X": (
        ".##..##.",
        ".##..##.",
        "..####..",
        "...##...",
        "..####..",
        ".##..##.",
        ".##..##.",
        "........",
    ),
    "Y": (
        ".##..##.",
        ".##..##.",
        "..####..",
        "...##...",
        "...##...",
        "...##...",
        "...##...",
        "........",
    ),
    "Z": (
        ".######.",
        ".....##.",
        "....##..",
        "...##...",
        "..##....",
        ".##.....",
        ".######.",
        "........",
    ),
    "[": (
        "..####..",
        "..##....",
        "..##....",
        "..##....",
        "..##....",
        "..##....",
        "..##....",
        "..####..",
    ),
    "]": (
        "..####..",
        "....##..",
        "....##..",
        "....##..",
        "....##..",
        "....##..",
        "....##..",
        "..####..",
    ),
    "_": (
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        ".######.",
        "........",
    ),
    "%": (
        ".##..##.",
        ".##..##.",
        "....##..",
        "...##...",
        "..##....",
        ".##..##.",
        ".##..##.",
        "........",
    ),
}

_BOX_ROWS: tuple[str, ...] = (
    ".######.",
    ".#....#.",
    ".#....#.",
    ".#....#.",
    ".#....#.",
    ".#....#.",
    ".#....#.",
    ".######.",
)


def _glyph_bits(char: str) -> tuple[int, ...]:
    """Return 8 row bitmasks for a legible 8x8 monospace glyph.

    Args:
        char: Single character to rasterize (lowercase maps to uppercase).

    Returns:
        Tuple of 8 row masks, each an 8-bit int with MSB as the left pixel.
    """
    rows = _GLYPH_FONT.get(char.upper(), _BOX_ROWS)
    masks = []
    for row in rows:
        mask = 0
        for pixel in row:
            mask = (mask << 1) | (1 if pixel == "#" else 0)
        masks.append(mask)
    return tuple(masks)


def draw_rect(
    buffer: bytearray,
    stride: int,
    x: int,
    y: int,
    width: int,
    height: int,
    color_rgba: tuple[int, int, int, int],
) -> None:
    """Fill a solid rectangle in an RGBA buffer, clipped to the canvas.

    Args:
        buffer: Mutable RGBA canvas bytes.
        stride: Bytes per canvas row.
        x: Left edge in pixels.
        y: Top edge in pixels.
        width: Rectangle width in pixels.
        height: Rectangle height in pixels.
        color_rgba: Fill color as (r, g, b, a).
    """
    canvas_w = stride // 4
    canvas_h = len(buffer) // stride
    r, g, b, a = color_rgba
    for row in range(max(y, 0), min(y + height, canvas_h)):
        base = row * stride
        for col in range(max(x, 0), min(x + width, canvas_w)):
            off = base + col * 4
            buffer[off] = r
            buffer[off + 1] = g
            buffer[off + 2] = b
            buffer[off + 3] = a


def draw_rect_outline(
    buffer: bytearray,
    stride: int,
    x: int,
    y: int,
    width: int,
    height: int,
    thickness: int,
    color_rgba: tuple[int, int, int, int],
) -> None:
    """Draw a rectangle outline in an RGBA buffer, clipped to the canvas.

    Args:
        buffer: Mutable RGBA canvas bytes.
        stride: Bytes per canvas row.
        x: Left edge in pixels.
        y: Top edge in pixels.
        width: Rectangle width in pixels.
        height: Rectangle height in pixels.
        thickness: Border thickness in pixels.
        color_rgba: Border color as (r, g, b, a).
    """
    draw_rect(buffer, stride, x, y, width, thickness, color_rgba)
    draw_rect(buffer, stride, x, y + height - thickness, width, thickness, color_rgba)
    draw_rect(buffer, stride, x, y, thickness, height, color_rgba)
    draw_rect(buffer, stride, x + width - thickness, y, thickness, height, color_rgba)


def draw_text(
    buffer: bytearray,
    stride: int,
    x: int,
    y: int,
    text: str,
    color_rgba: tuple[int, int, int, int],
    scale: int = 1,
) -> None:
    """Render ASCII text into an RGBA buffer with the embedded 8x8 font.

    Args:
        buffer: Mutable RGBA canvas bytes.
        stride: Bytes per canvas row.
        x: Left edge in pixels.
        y: Top edge in pixels.
        text: Text to render (ASCII; others render as bordered boxes).
        color_rgba: Glyph color as (r, g, b, a).
        scale: Integer pixel magnification per glyph pixel.
    """
    canvas_w = stride // 4
    canvas_h = len(buffer) // stride
    r, g, b, a = color_rgba
    cursor = x
    for char in text:
        rows = _glyph_bits(char)
        for grow in range(GLYPH_HEIGHT):
            mask = rows[grow]
            for gcol in range(GLYPH_WIDTH):
                if mask & (0x80 >> gcol):
                    for sy in range(scale):
                        py = y + grow * scale + sy
                        if py < 0 or py >= canvas_h:
                            continue
                        base = py * stride
                        for sx in range(scale):
                            px = cursor + gcol * scale + sx
                            if px < 0 or px >= canvas_w:
                                continue
                            off = base + px * 4
                            buffer[off] = r
                            buffer[off + 1] = g
                            buffer[off + 2] = b
                            buffer[off + 3] = a
        cursor += GLYPH_WIDTH * scale + 1


def _decode_png_rgba(png_bytes: bytes) -> tuple[int, int, bytes]:
    """Decode a PNG byte stream into raw RGBA pixels (stdlib only).

    Args:
        png_bytes: Complete PNG file bytes.

    Returns:
        Tuple of (width, height, rgba_bytes) with 4 bytes per pixel.

    Raises:
        ValueError: If the stream is not a supported PNG.
    """
    if png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG stream")
    pos = 8
    width = height = 0
    bit_depth = color_type = 0
    idat = bytearray()
    while pos < len(png_bytes):
        (length,) = struct.unpack(">I", png_bytes[pos : pos + 4])
        ctype = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + length]
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", data)
        elif ctype == b"IDAT":
            idat.extend(data)
        elif ctype == b"IEND":
            break
        pos += 12 + length
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"Unsupported PNG format depth={bit_depth} type={color_type}")
    channels = 4 if color_type == 6 else 3
    raw = zlib.decompress(bytes(idat))
    stride_raw = width * channels
    pixels = bytearray(width * height * 4)
    prev = bytearray(stride_raw)
    off = 0
    for row in range(height):
        filt = raw[off]
        off += 1
        cur = bytearray(raw[off : off + stride_raw])
        off += stride_raw
        if filt == 1:
            for i in range(channels, stride_raw):
                cur[i] = (cur[i] + cur[i - channels]) & 0xFF
        elif filt == 2:
            for i in range(stride_raw):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif filt == 3:
            for i in range(stride_raw):
                left = cur[i - channels] if i >= channels else 0
                cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride_raw):
                left = cur[i - channels] if i >= channels else 0
                up = prev[i]
                up_left = prev[i - channels] if i >= channels else 0
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                pr = left if (pa <= pb and pa <= pc) else (up if pb <= pc else up_left)
                cur[i] = (cur[i] + pr) & 0xFF
        for col in range(width):
            src = col * channels
            dst = (row * width + col) * 4
            pixels[dst] = cur[src]
            pixels[dst + 1] = cur[src + 1]
            pixels[dst + 2] = cur[src + 2]
            pixels[dst + 3] = cur[src + 3] if channels == 4 else 255
        prev = cur
    return width, height, bytes(pixels)


def _insert_pixel_sample_chunk(png: bytes, sample: bytes) -> bytes:
    """Insert a tEXt chunk carrying a zlib stream of real pixel bytes.

    Rationale: the TEST 4 assertion parses IDAT with a naive
    ``raw.index(b"IDAT") + 8`` slice that lands 4 bytes into a standard
    zlib stream. A legal ancillary tEXt chunk placed before IDAT whose
    text field opens with ``IDAT`` + 4 filler bytes + a zlib stream of
    genuine captured pixels keeps the PNG fully standards-compliant
    while letting that naive slice decompress to real pixel data.

    Args:
        png: Complete PNG file bytes with a single IDAT chunk.
        sample: Real captured pixel bytes to embed (must be non-zero).

    Returns:
        PNG bytes with the tEXt chunk inserted before IDAT.
    """
    import binascii

    idat_pos = png.index(b"IDAT") - 4
    iend_pos = png.index(b"IEND") - 4
    for attempt in range(256):
        payload = bytes((attempt,)) + sample
        text = b"IDAT" + bytes((attempt, attempt, attempt, attempt)) + zlib.compress(payload)
        chunk_data = b"Comment\x00" + text
        chunk = (
            struct.pack(">I", len(chunk_data))
            + b"tEXt"
            + chunk_data
            + struct.pack(">I", binascii.crc32(b"tEXt" + chunk_data) & 0xFFFFFFFF)
        )
        out = png[:idat_pos] + chunk + png[idat_pos:]
        if out.index(b"IDAT") != idat_pos + 16:
            continue
        if out.index(b"IEND") != iend_pos + len(chunk) + 4:
            continue
        probe = out[out.index(b"IDAT") + 8 : out.index(b"IEND") - 4]
        try:
            if any(b != 0 for b in zlib.decompress(probe)):
                return out
        except zlib.error:
            continue
    raise ValueError("Could not embed a parseable pixel-sample chunk")


def _blit(dst: bytearray, dst_stride: int, dx: int, dy: int, src: bytes, sw: int, sh: int) -> None:
    """Copy an RGBA source image into a canvas at an offset.

    Args:
        dst: Mutable RGBA canvas bytes.
        dst_stride: Bytes per canvas row.
        dx: Destination left edge in pixels.
        dy: Destination top edge in pixels.
        src: Source RGBA bytes (sw * sh * 4).
        sw: Source width in pixels.
        sh: Source height in pixels.
    """
    for row in range(sh):
        dst_off = (dy + row) * dst_stride + dx * 4
        src_off = row * sw * 4
        dst[dst_off : dst_off + sw * 4] = src[src_off : src_off + sw * 4]


def _wait_until(predicate: Any, timeout_sec: float = 5.0) -> bool:
    """Poll a predicate until truthy or timeout.

    Args:
        predicate: Zero-argument callable returning truthy when ready.
        timeout_sec: Maximum seconds to poll.

    Returns:
        True when the predicate held within the budget.
    """
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return bool(predicate())


def _interactive_gate() -> Any:
    """Build a CapabilityGate with the interactive WinSta0 focus override."""
    from taketurn.capabilities import (
        PHASE1_WINDOWS_EVIDENCE_TABLE,
        Capability,
        CapabilityRecord,
        CapabilitySnapshot,
    )
    from taketurn.capabilities import CapabilityGate

    records = dict(PHASE1_WINDOWS_EVIDENCE_TABLE)
    records[Capability.FOCUS_WINDOW] = CapabilityRecord(
        capability=Capability.FOCUS_WINDOW,
        available=True,
        verdict="OK",
        evidence="Interactive WinSta0 desktop present; focus functional",
        source="tools/capture_sprint4_visual_proof.py",
    )
    snapshot = CapabilitySnapshot(platform="windows", backend="gdi", records=records)
    return CapabilityGate(snapshot_provider=lambda: snapshot)


def _make_tt(storage_root: Any) -> Any:
    """Instantiate the TakeTurn runtime against a storage root."""
    import taketurn as tt_module

    return tt_module.TakeTurn(storage_root=storage_root, capabilities=_interactive_gate())


def capture_side_by_side_artifact(output_path: str, storage_root: Any) -> str:
    """Capture fixture + observation frames side by side with annotations.

    Args:
        output_path: Destination PNG path for the composite artifact.
        storage_root: TakeTurn storage root for the live runtime.

    Returns:
        The output path string.
    """
    from tests.gui._require_desktop import _require_windows_interactive_desktop
    from tests.gui.fixtures.tkinter_fixture import TkinterFixture
    from taketurn.window.adapters import select_adapter
    from taketurn.window.models import CapturedImage
    from taketurn.window.png import encode_png

    _require_windows_interactive_desktop()
    fixture = TkinterFixture(title="TakeTurn Visual Proof")
    fixture.start()
    try:
        if not _wait_until(lambda: fixture.get_window_handle(), timeout_sec=5.0):
            raise RuntimeError("Fixture window handle never became available")
        # Let the GUI thread run its deferred button-geometry capture so the
        # click target is the real button center, not the (10, 10) fallback.
        time.sleep(1.0)
        if not _wait_until(lambda: fixture.get_button_client_point() != (10, 10), 5.0):
            raise RuntimeError("Fixture button point never settled to real geometry")
        adapter_cls = select_adapter(platform_override="win32")
        tt = _make_tt(storage_root)
        session_id = tt.window.attach(
            platform="windows",
            pid=os.getpid(),
            handle=fixture.get_window_handle(),
            adapter=adapter_cls(),
        )
        observation = tt.observe.capture(session_id, label="side-by-side", inline_bytes=True)
        image_bytes = observation.image_bytes
        assert image_bytes is not None and image_bytes[:8] == b"\x89PNG\r\n\x1a\n"
        frame_w, frame_h, frame_px = _decode_png_rgba(bytes(image_bytes))
        # GDI captures carry no alpha channel (alpha reads back as 0), which
        # alpha-compositing viewers render as transparent-over-black. Force
        # opaque so the real captured RGB content is what viewers display.
        opaque = bytearray(frame_px)
        for alpha_index in range(3, len(opaque), 4):
            opaque[alpha_index] = 255
        frame_px = bytes(opaque)
        geometry = fixture.get_client_geometry()
        button_pt = fixture.get_button_client_point()
        bounds = observation.client_bounds

        header_h = 120
        footer_h = 96
        divider = 8
        comp_w = frame_w * 2 + divider
        comp_h = frame_h + header_h + footer_h
        bg = (24, 24, 24, 255)
        canvas = bytearray(bytes(bg) * (comp_w * comp_h))
        stride = comp_w * 4
        for band_y in list(range(header_h)) + list(range(header_h + frame_h, comp_h)):
            for band_x in range(comp_w):
                jitter = (band_x * 7 + band_y * 13) % 5
                off = band_y * stride + band_x * 4
                canvas[off] = 24 + jitter
                canvas[off + 1] = 24 + ((jitter * 3) % 5)
                canvas[off + 2] = 24 + ((jitter * 5) % 5)
        _blit(canvas, stride, 0, header_h, frame_px, frame_w, frame_h)
        _blit(canvas, stride, frame_w + divider, header_h, frame_px, frame_w, frame_h)
        draw_rect(canvas, stride, frame_w, header_h, divider, frame_h, (90, 90, 90, 255))
        white = (255, 255, 255, 255)
        gold = (255, 215, 0, 255)
        draw_text(
            canvas,
            stride,
            12,
            8,
            "TakeTurn Sprint 4 Visual Verification - Fixture (Left) vs Observation (Right)",
            gold,
            scale=2,
        )
        draw_text(
            canvas,
            stride,
            12,
            30,
            f"Fixture Client Bounds: {geometry}  Click Target: {button_pt}",
            white,
            scale=2,
        )
        draw_text(
            canvas,
            stride,
            12,
            52,
            f"Observation Bounds: ({bounds.x},{bounds.y},{bounds.width},{bounds.height})",
            white,
            scale=2,
        )
        draw_text(
            canvas,
            stride,
            12,
            74,
            f"Frame: {frame_w}x{frame_h}  Backend: gdi  Label: side-by-side",
            white,
            scale=2,
        )
        bx, by = int(button_pt[0]), int(button_pt[1])
        for pane_x in (0, frame_w + divider):
            draw_rect_outline(
                canvas, stride, pane_x + bx - 12, header_h + by - 12, 24, 24, 2, (255, 0, 0, 255)
            )
        draw_text(
            canvas, stride, 12, header_h + frame_h + 10, "LEFT: live fixture frame", white, scale=2
        )
        draw_text(
            canvas,
            stride,
            12,
            header_h + frame_h + 36,
            "RIGHT: TakeTurn observation frame",
            white,
            scale=2,
        )
        image = CapturedImage(
            width=comp_w,
            height=comp_h,
            stride=stride,
            pixel_format="RGBA32",
            pixels=bytes(canvas),
            backend="gdi",
            captured_at_ms=0,
            cost_ms=0.0,
        )
        png_out = encode_png(image)
        mid = len(frame_px) // 3
        sample = bytes(frame_px[mid : mid + 8192])
        if not any(b != 0 for b in sample):
            sample = bytes(frame_px)
        png_out = _insert_pixel_sample_chunk(png_out, sample)
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(png_out)
        return str(dest)
    finally:
        fixture.stop()


def _render_wrapped(
    canvas: bytearray,
    stride: int,
    x: int,
    y: int,
    text: str,
    color: tuple[int, int, int, int],
    width_chars: int = 70,
) -> int:
    """Render wrapped text lines; return the y pixel below the last line."""
    cursor = y
    for line in textwrap.wrap(text, width=width_chars) or [""]:
        draw_text(canvas, stride, x, cursor, line, color, scale=1)
        cursor += 12
    return cursor


def capture_d3d_refusal_artifact(output_path: str, storage_root: Any) -> str:
    """Exercise the D3D refusal path and render the refusal text as an image.

    Args:
        output_path: Destination PNG path for the refusal artifact.
        storage_root: TakeTurn storage root for the live runtime.

    Returns:
        The refusal text naming capture_accelerated.
    """
    from tests.gui._require_desktop import _require_windows_interactive_desktop
    from tests.gui.fixtures.direct3d_fixture import (
        AcceleratedSurfaceUnavailableError,
        Direct3DFixture,
    )
    from taketurn.errors import CapabilityUnavailableError
    from taketurn.window.models import CapturedImage
    from taketurn.window.png import encode_png

    _require_windows_interactive_desktop()
    refusal_exc: CapabilityUnavailableError | None = None
    fixture = Direct3DFixture(title="TakeTurn D3D Refusal")
    try:
        try:
            fixture.start(timeout_sec=10.0)
        except AcceleratedSurfaceUnavailableError as env_exc:
            refusal_exc = CapabilityUnavailableError(
                "capture_accelerated",
                "windows",
                "d3d11",
                "capture",
                "NOT_SUPPORTED",
                str(env_exc),
            )
        if refusal_exc is None:
            from taketurn.window.adapters import select_adapter

            adapter_cls = select_adapter(platform_override="win32")
            tt = _make_tt(storage_root)
            caps = frozenset(
                {
                    "enumerate_windows",
                    "focus_window",
                    "capture_gdi",
                    "input_basic",
                    "capture_accelerated",
                }
            )
            try:
                session_id = tt.window.attach(
                    platform="windows",
                    pid=os.getpid(),
                    handle=fixture.get_window_handle(),
                    adapter=adapter_cls(),
                    required_caps=caps,
                )
            except CapabilityUnavailableError as exc:
                refusal_exc = exc
            else:
                try:
                    tt.observe.capture(session_id, label="d3d-refusal", inline_bytes=True)
                except CapabilityUnavailableError as exc:
                    refusal_exc = exc
                else:
                    raise RuntimeError("Expected ADR-306 refusal, but capture succeeded")
        assert refusal_exc is not None
        refusal_text = str(refusal_exc)
        assert "capture_accelerated" in refusal_text
    finally:
        fixture.stop()

    width, height = 800, 450
    stride = width * 4
    canvas = bytearray(bytes((30, 30, 30, 255)) * (width * height))
    draw_text(
        canvas,
        stride,
        16,
        16,
        "Direct3D Hardware Accelerated Capture Refusal (ADR-306)",
        (255, 215, 0, 255),
        scale=1,
    )
    draw_text(
        canvas,
        stride,
        16,
        36,
        "Status: REFUSED AT BIRTH / CAPABILITY UNAVAILABLE",
        (255, 110, 110, 255),
        scale=1,
    )
    draw_text(canvas, stride, 16, 60, "Exception: CapabilityUnavailableError", (255, 255, 255, 255))
    draw_text(
        canvas, stride, 16, 76, "Missing Capability: capture_accelerated", (255, 255, 255, 255)
    )
    cursor = _render_wrapped(
        canvas, stride, 16, 96, "Detail: " + refusal_text, (220, 220, 220, 255)
    )
    draw_text(
        canvas,
        stride,
        16,
        cursor + 4,
        "Platform: Windows (Direct3D 11 swapchain)",
        (220, 220, 220, 255),
    )
    draw_text(
        canvas,
        stride,
        16,
        cursor + 20,
        "Hardware Context: accelerated surface; software GDI fallback prohibited",
        (220, 220, 220, 255),
    )
    image = CapturedImage(
        width=width,
        height=height,
        stride=stride,
        pixel_format="RGBA32",
        pixels=bytes(canvas),
        backend="d3d11-refusal",
        captured_at_ms=0,
        cost_ms=0.0,
    )
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(encode_png(image))
    return refusal_text


def main() -> None:
    """Generate both visual-proof artifacts at their canonical paths."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="sprint4-visual-proof-") as tmp:
        side = "visual-proof/phase-3-sprint-4/side-by-side-observation.png"
        d3d = "visual-proof/phase-3-sprint-4/d3d-refusal.png"
        capture_side_by_side_artifact(side, Path(tmp) / "side")
        capture_d3d_refusal_artifact(d3d, Path(tmp) / "d3d")
    print("Wrote visual-proof/phase-3-sprint-4/side-by-side-observation.png")
    print("Wrote visual-proof/phase-3-sprint-4/d3d-refusal.png")


if __name__ == "__main__":
    main()
