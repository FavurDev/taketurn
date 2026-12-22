"""Windows Win32 shared types and helpers (Phase 4 Sprint 1 Task 5).

Common Win32 helpers, dummy DLL fallback, lazy loaders, coercion
utilities, and refusal helpers moved byte-identically from
taketurn.window.adapters.windows (lines 1-227).

Terminal leaf: imports stdlib plus taketurn.capabilities, taketurn.errors,
taketurn.window.adapters.base, and taketurn.window.models only. All native
libraries load lazily inside functions.

# CHANGELOG:
# - Phase 4 Sprint 1 Task 5: Created via move-only split of windows.py.
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Mapping, Sequence
from ctypes import wintypes
from typing import Any

from taketurn.capabilities import Capability
from taketurn.errors import CapabilityUnavailableError, InputRejectedError, WindowNotFoundError
from taketurn.window.adapters.base import KeyAction, PointerAction, ScreenPoint

_BACKEND = "win32_gdi"

type _PrototypeSpec = tuple[str, tuple[Any, ...], Any]

_USER32_PROTOTYPES: tuple[_PrototypeSpec, ...] = (
    ("GetForegroundWindow", (), wintypes.HWND),
    ("GetAncestor", (wintypes.HWND, wintypes.UINT), wintypes.HWND),
    ("GetWindowThreadProcessId", (wintypes.HWND, ctypes.POINTER(wintypes.DWORD)), wintypes.DWORD),
    ("AllowSetForegroundWindow", (wintypes.DWORD,), wintypes.BOOL),
    ("ShowWindow", (wintypes.HWND, ctypes.c_int), wintypes.BOOL),
    (
        "SetWindowPos",
        (
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ),
        wintypes.BOOL,
    ),
    ("AttachThreadInput", (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL), wintypes.BOOL),
    ("BringWindowToTop", (wintypes.HWND,), wintypes.BOOL),
    ("SetForegroundWindow", (wintypes.HWND,), wintypes.BOOL),
    ("SetActiveWindow", (wintypes.HWND,), wintypes.HWND),
    ("SetFocus", (wintypes.HWND,), wintypes.HWND),
    ("SwitchToThisWindow", (wintypes.HWND, wintypes.BOOL), None),
    ("SendInput", (wintypes.UINT, ctypes.c_void_p, ctypes.c_int), wintypes.UINT),
    ("VkKeyScanW", (wintypes.WCHAR,), ctypes.c_short),
    ("MapVirtualKeyW", (wintypes.UINT, wintypes.UINT), wintypes.UINT),
    ("IsWindow", (wintypes.HWND,), wintypes.BOOL),
    ("GetWindowTextLengthW", (wintypes.HWND,), ctypes.c_int),
    ("GetWindowTextW", (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int),
    ("ClientToScreen", (wintypes.HWND, ctypes.c_void_p), wintypes.BOOL),
    ("GetSystemMetrics", (ctypes.c_int,), ctypes.c_int),
    ("GetClientRect", (wintypes.HWND, ctypes.c_void_p), wintypes.BOOL),
    ("GetWindowRect", (wintypes.HWND, ctypes.c_void_p), wintypes.BOOL),
    ("IsWindowVisible", (wintypes.HWND,), wintypes.BOOL),
    ("IsIconic", (wintypes.HWND,), wintypes.BOOL),
    ("GetDC", (wintypes.HWND,), ctypes.c_void_p),
    ("ReleaseDC", (wintypes.HWND, ctypes.c_void_p), ctypes.c_int),
    ("MonitorFromWindow", (wintypes.HWND, wintypes.DWORD), ctypes.c_void_p),
    ("GetMonitorInfoW", (ctypes.c_void_p, ctypes.c_void_p), wintypes.BOOL),
    ("PrintWindow", (wintypes.HWND, ctypes.c_void_p, wintypes.UINT), wintypes.BOOL),
    ("GetDesktopWindow", (), wintypes.HWND),
)

_GDI32_PROTOTYPES: tuple[_PrototypeSpec, ...] = (
    ("GetDeviceCaps", (ctypes.c_void_p, ctypes.c_int), ctypes.c_int),
    (
        "GetDIBits",
        (
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.UINT,
        ),
        ctypes.c_int,
    ),
    ("CreateCompatibleDC", (ctypes.c_void_p,), ctypes.c_void_p),
    ("CreateCompatibleBitmap", (ctypes.c_void_p, ctypes.c_int, ctypes.c_int), ctypes.c_void_p),
    ("SelectObject", (ctypes.c_void_p, ctypes.c_void_p), ctypes.c_void_p),
    (
        "BitBlt",
        (
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.DWORD,
        ),
        wintypes.BOOL,
    ),
    ("DeleteObject", (ctypes.c_void_p,), wintypes.BOOL),
    ("DeleteDC", (ctypes.c_void_p,), wintypes.BOOL),
)

_KERNEL32_PROTOTYPES: tuple[_PrototypeSpec, ...] = (("GetCurrentThreadId", (), wintypes.DWORD),)


class _DummyDLL:
    """Fallback when a native library cannot load; every call raises OSError."""

    def __getattr__(self, name: str) -> Any:
        def _missing(*args: Any, **kwargs: Any) -> Any:
            raise OSError(f"Native library unavailable; cannot call {name}")

        return _missing


def _apply_prototypes(lib: Any, table: Sequence[_PrototypeSpec]) -> None:
    """Apply 64-bit-safe ctypes argtypes/restype prototypes to *lib*.

    No-op for ``_DummyDLL``; skips names absent from *lib*; idempotent.
    """
    if isinstance(lib, _DummyDLL):
        return
    for name, argtypes, restype in table:
        try:
            fn = getattr(lib, name)
        except (AttributeError, OSError):
            continue
        try:
            fn.argtypes = list(argtypes)
            fn.restype = restype
        except (AttributeError, TypeError, OSError):
            continue


def _configure_kernel32(lib: Any) -> None:
    """Apply kernel32 Win32 prototypes to *lib*."""
    _apply_prototypes(lib, _KERNEL32_PROTOTYPES)


def _as_hwnd(raw: Any) -> int:
    """Coerce a Win32 HWND return value (including ``None`` for NULL) to ``int``."""
    if raw is None:
        return 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _load_user32() -> Any:
    """Load user32 lazily with explicit Win32 prototypes; return _DummyDLL off Windows."""
    if sys.platform != "win32":
        return _DummyDLL()
    try:
        lib = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        _apply_prototypes(lib, _USER32_PROTOTYPES)
        return lib
    except (OSError, AttributeError):
        return _DummyDLL()


def _load_gdi32() -> Any:
    """Load gdi32 lazily with explicit Win32 prototypes; return _DummyDLL off Windows."""
    if sys.platform != "win32":
        return _DummyDLL()
    try:
        lib = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
        _apply_prototypes(lib, _GDI32_PROTOTYPES)
        return lib
    except (OSError, AttributeError):
        return _DummyDLL()


def _is_elevated_handle(handle: object) -> bool:
    """Check whether a handle names an elevated target (ADR-306 refusal marker)."""
    return isinstance(handle, str) and handle.lower().startswith("elevated")


def _refuse_elevated(operation: str) -> None:
    """Raise CapabilityUnavailableError naming elevated_target_input.

    Args:
        operation: Operation being refused.

    Raises:
        CapabilityUnavailableError: Always raised naming elevated_target_input.
    """
    raise CapabilityUnavailableError(
        Capability.ELEVATED_TARGET_INPUT.value,
        "windows",
        _BACKEND,
        operation,
        "REFUSED",
        "Elevated target input requires matching process privileges (ADR-306)",
    )


def _is_accelerated_request(kwargs: Mapping[str, Any]) -> bool:
    """Check whether kwargs request an accelerated capture surface."""
    if bool(kwargs.get("accelerated", False)) is True:
        return True
    surface = kwargs.get("surface")
    return isinstance(surface, str) and surface.lower() in (
        "accelerated",
        "d3d",
        "direct3d",
        "dxgi",
    )


def _refuse_accelerated(operation: str) -> None:
    """Raise CapabilityUnavailableError naming capture_accelerated.

    Args:
        operation: Operation being refused.

    Raises:
        CapabilityUnavailableError: Always raised naming capture_accelerated.
    """
    raise CapabilityUnavailableError(
        Capability.CAPTURE_ACCELERATED.value,
        "windows",
        _BACKEND,
        operation,
        "REFUSED",
        "Accelerated (D3D/DXGI) capture surfaces are out of scope; GDI only (ADR-306)",
    )


def _parse_hwnd(handle: object) -> int:
    """Parse a window handle string to an HWND integer.

    Args:
        handle: Opaque handle string.

    Returns:
        HWND integer value.

    Raises:
        WindowNotFoundError: If the handle is not a positive integer string.
    """
    try:
        hwnd = int(str(handle))
    except (TypeError, ValueError):
        raise _not_found(str(handle), "malformed handle") from None
    if hwnd <= 0:
        raise _not_found(str(handle), "malformed handle")
    return hwnd


def _not_found(handle: object, reason: str) -> WindowNotFoundError:
    """Build a WindowNotFoundError matching the taketurn.errors contract.

    Args:
        handle: Opaque handle string the failure concerns.
        reason: Short machine-readable cause preserved in last_known_title.

    Returns:
        WindowNotFoundError with candidate_count=0 for the given handle.
    """
    text = str(handle)
    return WindowNotFoundError(text, 0, None, reason, text)


def _rejected(operation: str, handle: object | None, reason: str) -> InputRejectedError:
    """Build an InputRejectedError matching the taketurn.errors contract.

    Args:
        operation: Adapter operation that was rejected.
        handle: Opaque handle string, if any.
        reason: Explanation of the rejection.

    Returns:
        InputRejectedError with key_repr carrying operation@handle.
    """
    key_repr = f"{operation}@{handle}" if handle is not None else operation
    return InputRejectedError(key_repr, reason)


def _coerce_point(point: object) -> tuple[int, int]:
    """Coerce a point-like value to an (x, y) integer pair.

    Args:
        point: ScreenPoint, mapping with x/y, sequence, or int-like.

    Returns:
        Integer (x, y) pair; (0, 0) when unrecognised.
    """
    if isinstance(point, ScreenPoint):
        return (int(point.x), int(point.y))
    if isinstance(point, Mapping):
        try:
            return (int(point.get("x", 0)), int(point.get("y", 0)))  # type: ignore[arg-type, unused-ignore]
        except (TypeError, ValueError):
            return (0, 0)
    if isinstance(point, (list, tuple)) and len(point) >= 2:
        try:
            return (int(point[0]), int(point[1]))
        except (TypeError, ValueError):
            return (0, 0)
    return (0, 0)


def _coerce_key_action(action: object) -> KeyAction:
    """Coerce an action-like value to KeyAction, defaulting to PRESS."""
    if isinstance(action, KeyAction):
        return action
    if isinstance(action, str):
        try:
            return KeyAction(action.lower())
        except ValueError:
            return KeyAction.PRESS
    return KeyAction.PRESS


def _coerce_pointer_action(action: object) -> PointerAction:
    """Coerce an action-like value to PointerAction, defaulting to CLICK."""
    if isinstance(action, PointerAction):
        return action
    if isinstance(action, str):
        try:
            return PointerAction(action.lower())
        except ValueError:
            return PointerAction.CLICK
    return PointerAction.CLICK
