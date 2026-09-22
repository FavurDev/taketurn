"""Windows Win32 bounds submodule (Phase 4 Sprint 1 Task 5).

Bounds measurement, liveness, renderability, DPI scaling, and monitor
discovery moved byte-identically from taketurn.window.adapters.windows
(get_bounds, is_alive, is_renderable, dpi_scale, monitor_of).

Terminal leaf: stdlib + allowed taketurn roots only; sibling helpers via
relative `from . import` (scanner-skipped). All ctypes loads stay inside
function bodies.

# CHANGELOG:
# - Phase 4 Sprint 1 Task 5: Created via move-only split of windows.py.
"""

from __future__ import annotations

from collections.abc import Callable

from taketurn.errors import WindowNotFoundError
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.models import Bounds, CoordinateSpace, MonitorInfo

from . import windows_types as _types


def get_bounds_impl(handle: str) -> BoundsPair:
    """Return client and window bounds for a handle.

    Args:
        handle: Opaque window handle string.

    Returns:
        BoundsPair with CLIENT client bounds and SCREEN window bounds.

    Raises:
        WindowNotFoundError: If the handle is stale or malformed.
    """
    import ctypes
    import ctypes.wintypes as wintypes

    hwnd = _types._parse_hwnd(handle)
    user32 = _types._load_user32()

    class _Rect(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    try:
        if not user32.IsWindow(hwnd):
            raise _types._not_found(handle, "stale handle")
        client_rect = _Rect()
        if not user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
            raise _types._not_found(handle, "GetClientRect failed")
        window_rect = _Rect()
        if not user32.GetWindowRect(hwnd, ctypes.byref(window_rect)):
            raise _types._not_found(handle, "GetWindowRect failed")
    except WindowNotFoundError:
        raise
    except OSError as exc:
        raise _types._not_found(handle, f"bounds probe failed: {exc}") from exc
    client = Bounds(
        x=0,
        y=0,
        width=max(int(client_rect.right), 1),
        height=max(int(client_rect.bottom), 1),
        space=CoordinateSpace.CLIENT,
    )
    window = Bounds(
        x=int(window_rect.left),
        y=int(window_rect.top),
        width=max(int(window_rect.right - window_rect.left), 1),
        height=max(int(window_rect.bottom - window_rect.top), 1),
        space=CoordinateSpace.SCREEN,
    )
    return BoundsPair(client=client, window=window)


def is_alive_impl(handle: str) -> bool:
    """Check whether a handle names a live window; never raises.

    Args:
        handle: Opaque window handle string.

    Returns:
        True when IsWindow reports live; False otherwise.
    """
    try:
        hwnd = _types._parse_hwnd(handle)
    except WindowNotFoundError:
        return False
    try:
        return bool(_types._load_user32().IsWindow(hwnd))
    except OSError:
        return False


def is_renderable_impl(handle: str) -> bool:
    """Check whether a window is visible and not iconic; never raises.

    Args:
        handle: Opaque window handle string.

    Returns:
        True when visible and not minimized; False otherwise.
    """
    try:
        hwnd = _types._parse_hwnd(handle)
    except WindowNotFoundError:
        return False
    try:
        user32 = _types._load_user32()
        return bool(user32.IsWindowVisible(hwnd)) and not bool(user32.IsIconic(hwnd))
    except OSError:
        return False


def dpi_scale_impl(handle: str) -> float:
    """Return the DPI scale for a window; 1.0 when unavailable.

    Args:
        handle: Opaque window handle string.

    Returns:
        DPI scale factor (dpi / 96.0).
    """
    try:
        hwnd = _types._parse_hwnd(handle)
    except WindowNotFoundError:
        return 1.0
    try:
        import ctypes

        try:
            shcore = ctypes.WinDLL("shcore", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
            dpi = shcore.GetDpiForWindow(hwnd)
            value = int(dpi)
            if value > 0:
                return value / 96.0
        except (OSError, AttributeError):
            pass
        user32 = _types._load_user32()
        hdc = user32.GetDC(0)
        if hdc:
            try:
                gdi32 = _types._load_gdi32()
                dpi = gdi32.GetDeviceCaps(hdc, 88)
                if int(dpi) > 0:
                    return int(dpi) / 96.0
            finally:
                user32.ReleaseDC(0, hdc)
    except (OSError, ValueError):
        return 1.0
    return 1.0


def monitor_of_impl(handle: str, dpi_scale_func: Callable[[str], float]) -> MonitorInfo:
    """Return the owning monitor for a window.

    Args:
        handle: Opaque window handle string.
        dpi_scale_func: Callback resolving the DPI scale for the handle.

    Returns:
        MonitorInfo for the owning monitor.

    Raises:
        WindowNotFoundError: If the handle is stale or malformed.
    """
    import ctypes
    import ctypes.wintypes as wintypes

    hwnd = _types._parse_hwnd(handle)
    user32 = _types._load_user32()

    class _Rect(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    try:
        if not user32.IsWindow(hwnd):
            raise _types._not_found(handle, "stale handle")
        monitor = user32.MonitorFromWindow(hwnd, 2)
        if not monitor:
            raise _types._not_found(handle, "MonitorFromWindow failed")

        class _MonitorInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", _Rect),
                ("rcWork", _Rect),
                ("dwFlags", wintypes.DWORD),
            ]

        mi = _MonitorInfo()
        # IMPLEMENTATION DECISION: cbSize is sizeof(MONITORINFO) = 40.
        # Rationale: Win32 requires the exact struct size; the prior
        # 40 + sizeof(RECT) = 56 over-counted and GetMonitorInfoW failed.
        # Alternatives: hard-code 40 (brittle across struct edits).
        mi.cbSize = ctypes.sizeof(_MonitorInfo)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
            raise _types._not_found(handle, "GetMonitorInfoW failed")
    except WindowNotFoundError:
        raise
    except OSError as exc:
        raise _types._not_found(handle, f"monitor probe failed: {exc}") from exc
    rect = mi.rcMonitor
    scale = dpi_scale_func(handle)
    return MonitorInfo(
        monitor_id=str(int(monitor)),
        bounds=Bounds(
            x=int(rect.left),
            y=int(rect.top),
            width=max(int(rect.right - rect.left), 1),
            height=max(int(rect.bottom - rect.top), 1),
            space=CoordinateSpace.SCREEN,
        ),
        dpi_scale=scale,
        is_primary=bool(mi.dwFlags & 1),
    )
