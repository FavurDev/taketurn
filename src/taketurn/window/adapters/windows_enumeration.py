"""Windows Win32 enumeration submodule (Phase 4 Sprint 1 Task 5).

Capability reporting and EnumWindows enumeration moved byte-identically
from taketurn.window.adapters.windows (capability_profile,
enumerate_windows, _matches).

Terminal leaf: stdlib + allowed taketurn roots only; sibling helpers via
relative `from . import` (scanner-skipped). All ctypes loads stay inside
function bodies.

# CHANGELOG:
# - Phase 4 Sprint 1 Task 5: Created via move-only split of windows.py.
"""

from __future__ import annotations

from typing import Any

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.window.adapters.base import AdapterCapabilityProfile
from taketurn.window.models import Size, WindowInfo, WindowSelector

from . import windows_types as _types


def build_windows_capability_profile() -> AdapterCapabilityProfile:
    """Return the adapter honesty profile; never raises.

    Returns:
        AdapterCapabilityProfile for platform windows, backend win32_gdi.
    """
    records: dict[Capability, CapabilityRecord] = {
        Capability.ENUMERATE_WINDOWS: CapabilityRecord(
            capability=Capability.ENUMERATE_WINDOWS,
            available=True,
            verdict="OK",
            evidence="EnumWindows top-level enumeration probe",
            source="src/taketurn/window/adapters/windows.py",
        ),
        Capability.FOCUS_WINDOW: CapabilityRecord(
            capability=Capability.FOCUS_WINDOW,
            available=True,
            verdict="OK",
            evidence="SetForegroundWindow single-attempt focus probe",
            source="src/taketurn/window/adapters/windows.py",
        ),
        Capability.CAPTURE_GDI: CapabilityRecord(
            capability=Capability.CAPTURE_GDI,
            available=True,
            verdict="OK",
            evidence="GDI BitBlt client-area capture probe",
            source="src/taketurn/window/adapters/windows.py",
        ),
        Capability.CAPTURE_ACCELERATED: CapabilityRecord(
            capability=Capability.CAPTURE_ACCELERATED,
            available=False,
            verdict="NEGATIVE_RESULT",
            evidence="Accelerated surface capture closed negative result",
            source="src/taketurn/window/adapters/windows.py",
        ),
        Capability.ELEVATED_TARGET_INPUT: CapabilityRecord(
            capability=Capability.ELEVATED_TARGET_INPUT,
            available=False,
            verdict="NEGATIVE_RESULT",
            evidence="Elevated target input refused without matching integrity level",
            source="src/taketurn/window/adapters/windows.py",
        ),
        Capability.INPUT_BASIC: CapabilityRecord(
            capability=Capability.INPUT_BASIC,
            available=True,
            verdict="OK",
            evidence="SendInput keyboard/pointer injection probe",
            source="src/taketurn/window/adapters/windows.py",
        ),
    }
    return AdapterCapabilityProfile(
        platform="windows",
        backend=_types._BACKEND,
        records=records,
        notes=[
            "Lazy guarded ctypes adapter",
            "GDI BitBlt capture; accelerated surfaces refused per ADR-306",
        ],
    )


def match_window_selector(info: WindowInfo, selector: WindowSelector | None) -> bool:
    """Check whether a window matches the selector.

    Args:
        info: Candidate window record.
        selector: Optional filter; None matches everything.

    Returns:
        True when the window matches.
    """
    if selector is None:
        return True
    if selector.handle is not None and info.handle != selector.handle:
        return False
    title_filter = selector.title_contains
    legacy = getattr(selector, "title_substring", None)
    if title_filter is None and legacy is not None:
        title_filter = legacy
    if title_filter is not None:
        title = info.title or ""
        if title_filter.lower() not in title.lower():
            return False
    if selector.process_id is not None and info.process_id != selector.process_id:
        return False
    if selector.process_name is not None and info.process_name != selector.process_name:
        return False
    return True


def enumerate_windows_impl(selector: WindowSelector | None = None) -> list[WindowInfo]:
    """List visible windows matching the selector.

    Args:
        selector: Optional title/process filter.

    Returns:
        Matching WindowInfo records; empty when unavailable.
    """
    import ctypes
    import ctypes.wintypes as wintypes

    user32 = _types._load_user32()
    found: list[WindowInfo] = []

    # Fast path: an explicit handle is an exact identity, not a search.
    # Tkinter fixture HWNDs (winfo_id) are valid visible windows that
    # EnumWindows does not list as top-level entries, so resolve the
    # handle directly via IsWindow instead of relying on enumeration.
    if selector is not None and selector.handle is not None:
        try:
            hwnd_int = int(selector.handle)
        except (TypeError, ValueError):
            return []
        try:
            if not user32.IsWindow(hwnd_int):
                return []
            length = user32.GetWindowTextLengthW(hwnd_int)
            buf = ctypes.create_unicode_buffer(max(length + 1, 1))
            user32.GetWindowTextW(hwnd_int, buf, length + 1)
            title = buf.value
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd_int, ctypes.byref(pid))
            info = WindowInfo(
                handle=str(hwnd_int),
                process_id=int(pid.value) if int(pid.value) > 0 else 1,
                process_name=None,
                title=title if title else None,
                client_size=None,  # type: ignore[arg-type]
                is_visible=bool(user32.IsWindowVisible(hwnd_int)),
                is_minimized=bool(user32.IsIconic(hwnd_int)),
            )
        except (OSError, ValueError):
            return []
        if match_window_selector(info, selector):
            return [info]
        return []

    def _callback(hwnd: Any, _lparam: Any) -> Any:
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(max(length + 1, 1))
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) <= 0:
                return True
            info = WindowInfo(
                handle=str(int(hwnd)),
                process_id=int(pid.value),
                process_name=None,
                title=title if title else None,
                client_size=Size(width=1, height=1),
                is_visible=True,
                is_minimized=bool(user32.IsIconic(hwnd)),
            )
            if match_window_selector(info, selector):
                found.append(info)
        except (OSError, ValueError):
            return True
        return True

    try:
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, wintypes.LPDWORD]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.EnumWindows.argtypes = [
            ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM),
            wintypes.LPARAM,
        ]
        user32.EnumWindows.restype = wintypes.BOOL
        enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)  # type: ignore[attr-defined, unused-ignore]
        user32.EnumWindows(enum_proc_type(_callback), 0)
    except (OSError, AttributeError):
        return []
    return found
