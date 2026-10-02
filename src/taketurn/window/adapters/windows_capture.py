"""Windows Win32 capture submodule (Phase 4 Sprint 1 Task 5).

GDI BitBlt client area capture moved byte-identically from
taketurn.window.adapters.windows (capture_client_area, _capture_gdi).

Terminal leaf: stdlib + allowed taketurn roots only; sibling helpers via
relative `from . import` (scanner-skipped). All ctypes loads stay inside
function bodies.

# CHANGELOG:
# - Phase 4 Sprint 1 Task 5: Created via move-only split of windows.py.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from taketurn.errors import WindowNotFoundError
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.models import Bounds, CapturedImage

from . import windows_types as _types


def _is_substantive_bgra(
    raw_bytes: bytes, width: int, height: int, min_lit_ratio: float = 0.005
) -> bool:
    """Check decoded BGRA bytes contain non-zero non-black content.

    Args:
        raw_bytes: Raw BGRA32 pixel buffer.
        width: Capture width in pixels.
        height: Capture height in pixels.
        min_lit_ratio: Minimum fraction of lit pixels required.

    Returns:
        True when channel variance is non-zero and lit-pixel ratio meets threshold.
    """
    total_pixels = width * height
    if total_pixels <= 0:
        return False
    if len(raw_bytes) < total_pixels * 4:
        return False
    # IMPLEMENTATION DECISION: early-exit once verdict is conclusive.
    # Rationale: large frames need not be fully walked. Alternatives: full scan, sampling.
    import math as _math

    needed_lit = _math.ceil(total_pixels * min_lit_ratio) if min_lit_ratio > 0 else 0
    lit_count = 0
    first_pixel = raw_bytes[0:3]
    has_variance = False
    for i in range(total_pixels):
        offset = i * 4
        b = raw_bytes[offset + 0]
        g = raw_bytes[offset + 1]
        r = raw_bytes[offset + 2]
        if b > 5 or g > 5 or r > 5:
            lit_count += 1
        if not has_variance and raw_bytes[offset : offset + 3] != first_pixel:
            has_variance = True
        if has_variance and lit_count >= needed_lit:
            return True
        remaining = total_pixels - (i + 1)
        if lit_count + remaining < needed_lit:
            return False
    if not has_variance:
        return False
    lit_ratio = lit_count / total_pixels
    return lit_ratio >= min_lit_ratio


def _try_printwindow(
    user32: object,
    gdi32: object,
    hwnd: int,
    mem_dc: object,
    bitmap: object,
    cap_w: int,
    cap_h: int,
    flag: int,
) -> bytes | None:
    """Attempt one PrintWindow capture and return substantive pixels or None.

    Args:
        user32: Loaded user32 module.
        gdi32: Loaded gdi32 module.
        hwnd: Target window handle value.
        mem_dc: Memory device context.
        bitmap: Compatible bitmap handle.
        cap_w: Capture width.
        cap_h: Capture height.
        flag: PrintWindow flag value (2 = RenderFullContent, 0 = legacy).

    Returns:
        Substantive BGRA32 bytes, or None when the attempt fails or is blank.
    """
    pw_result = user32.PrintWindow(hwnd, mem_dc, flag)  # type: ignore[attr-defined]
    if not pw_result:
        return None
    try:
        raw = _read_dib_buffer(gdi32, mem_dc, bitmap, cap_w, cap_h)
    except WindowNotFoundError:
        return None
    if raw and _is_substantive_bgra(raw, cap_w, cap_h):
        return raw
    return None


def _read_dib_buffer(
    gdi32: object, mem_dc: object, bitmap: object, cap_w: int, cap_h: int
) -> bytes:
    """Read the bitmap DIB into a raw BGRA buffer.

    Args:
        gdi32: Loaded gdi32 module.
        mem_dc: Memory device context.
        bitmap: Compatible bitmap handle.
        cap_w: Capture width.
        cap_h: Capture height.

    Returns:
        Raw BGRA32 bytes.

    Raises:
        WindowNotFoundError: If GetDIBits fails.
    """
    import ctypes
    import ctypes.wintypes as wintypes

    class _BmiHeader(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class _Bmi(ctypes.Structure):
        _fields_ = [("header", _BmiHeader), ("colors", wintypes.DWORD * 3)]

    bmi = _Bmi()
    bmi.header.biSize = ctypes.sizeof(_BmiHeader)
    bmi.header.biWidth = cap_w
    bmi.header.biHeight = -cap_h
    bmi.header.biPlanes = 1
    bmi.header.biBitCount = 32
    bmi.header.biCompression = 0
    row_bytes = cap_w * 4
    buffer = ctypes.create_string_buffer(row_bytes * cap_h)
    lines = gdi32.GetDIBits(mem_dc, bitmap, 0, cap_h, buffer, ctypes.byref(bmi), 0)  # type: ignore[attr-defined]
    if int(lines) != cap_h:
        raise _types._not_found("", "GetDIBits failed")
    return bytes(buffer.raw)


def capture_gdi_impl(
    hwnd: int, handle: str, region: Bounds | None, bounds_func: Callable[[str], BoundsPair]
) -> tuple[bytes, int, int]:
    """Run the GDI capture chain and return raw BGRA32 bytes.

    Args:
        hwnd: Target window handle value.
        handle: Opaque handle string for error context.
        region: Optional client-space sub-region.
        bounds_func: Callback resolving bounds for the handle.

    Returns:
        Tuple of (pixel bytes, width, height).

    Raises:
        WindowNotFoundError: If the window is stale or capture fails.
    """

    user32 = _types._load_user32()
    gdi32 = _types._load_gdi32()
    try:
        if not user32.IsWindow(hwnd):
            raise _types._not_found(handle, "stale handle")
        bounds = bounds_func(handle)
        full_w = bounds.client.width
        full_h = bounds.client.height
        if region is not None:
            src_x = max(int(region.x), 0)
            src_y = max(int(region.y), 0)
            cap_w = max(min(int(region.width), full_w - src_x), 1)
            cap_h = max(min(int(region.height), full_h - src_y), 1)
        else:
            src_x = 0
            src_y = 0
            cap_w = full_w
            cap_h = full_h
        hdc = user32.GetDC(hwnd)
        if not hdc:
            raise _types._not_found(handle, "GetDC failed")
        try:
            mem_dc = gdi32.CreateCompatibleDC(hdc)
            if not mem_dc:
                raise _types._not_found(handle, "CreateCompatibleDC failed")
            try:
                bitmap = gdi32.CreateCompatibleBitmap(hdc, cap_w, cap_h)
                if not bitmap:
                    raise _types._not_found(handle, "CreateCompatibleBitmap failed")
                try:
                    old = gdi32.SelectObject(mem_dc, bitmap)
                    captured_buffer: bytes | None = None
                    full = _try_printwindow(user32, gdi32, hwnd, mem_dc, bitmap, cap_w, cap_h, 2)
                    if full is not None:
                        gdi32.SelectObject(mem_dc, old)
                        return (full, cap_w, cap_h)
                    legacy_buffer = _try_printwindow(
                        user32, gdi32, hwnd, mem_dc, bitmap, cap_w, cap_h, 0
                    )
                    ok = gdi32.BitBlt(mem_dc, 0, 0, cap_w, cap_h, hdc, src_x, src_y, 0x00CC0020)
                    if ok:
                        try:
                            raw = _read_dib_buffer(gdi32, mem_dc, bitmap, cap_w, cap_h)
                        except WindowNotFoundError:
                            raw = b""
                        if raw and _is_substantive_bgra(raw, cap_w, cap_h):
                            captured_buffer = raw
                        elif legacy_buffer is not None:
                            captured_buffer = legacy_buffer
                        elif raw:
                            captured_buffer = raw
                    elif legacy_buffer is not None:
                        captured_buffer = legacy_buffer
                    gdi32.SelectObject(mem_dc, old)
                    if captured_buffer is None:
                        raise _types._not_found(
                            handle, "All capture attempts (PrintWindow and BitBlt) failed"
                        )
                    return (captured_buffer, cap_w, cap_h)
                finally:
                    gdi32.DeleteObject(bitmap)
            finally:
                gdi32.DeleteDC(mem_dc)
        finally:
            user32.ReleaseDC(hwnd, hdc)
    except WindowNotFoundError:
        raise
    except OSError as exc:
        raise _types._not_found(handle, f"GDI capture failed: {exc}") from exc


def capture_client_area_impl(
    handle: str,
    region: Bounds | None,
    bounds_func: Callable[[str], BoundsPair],
    **kwargs: Any,
) -> CapturedImage:
    """Capture the client area via the GDI BitBlt chain.

    Args:
        handle: Opaque window handle string.
        region: Optional client-space sub-region; None captures all.
        bounds_func: Callback resolving bounds for the handle.
        kwargs: May carry accelerated/surface flags which are refused.

    Returns:
        CapturedImage with BGRA32 pixels and measured cost_ms.

    Raises:
        CapabilityUnavailableError: If an accelerated surface is requested.
        WindowNotFoundError: If the handle is stale or malformed.
    """
    operation = "capture_client_area"
    if _types._is_accelerated_request(kwargs):
        _types._refuse_accelerated(operation)
    hwnd = _types._parse_hwnd(handle)
    started_ms = time.perf_counter()
    pixels, width, height = capture_gdi_impl(hwnd, handle, region, bounds_func)
    elapsed_ms = (time.perf_counter() - started_ms) * 1000.0
    return CapturedImage(
        width=width,
        height=height,
        stride=width * 4,
        pixel_format="BGRA32",
        pixels=pixels,
        backend=_types._BACKEND,
        captured_at_ms=time.time_ns() // 1_000_000,
        cost_ms=elapsed_ms,
    )
