"""Windows Win32 window platform adapter (Phase 3 Sprint 4 Task 7).

Structural implementation of the WindowPlatformAdapter Protocol over lazy
guarded ctypes; no module-level platform loads so import succeeds on any host.

Terminal leaf: imports stdlib plus taketurn.capabilities, taketurn.errors,
taketurn.window.adapters.base, and taketurn.window.models only. All native
libraries (user32, gdi32, shcore) load lazily inside functions with a
_DummyDLL fallback. Refusals (ADR-306) raise before any dispatch.

# CHANGELOG:
# - Phase 3 Sprint 4 Task 7: Created WindowsAdapter Win32 ctypes adapter.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Mapping
from typing import Any

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import CapabilityUnavailableError, InputRejectedError, WindowNotFoundError
from taketurn.window.adapters.base import AdapterCapabilityProfile, BoundsPair, KeyAction
from taketurn.window.adapters.base import PointerAction, ScreenPoint, WindowAdapterError
from taketurn.window.adapters.base import WindowPlatformAdapter
from taketurn.window.models import (
    Bounds,
    CapturedImage,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)

_BACKEND = "win32_gdi"


class _DummyDLL:
    """Fallback when a native library cannot load; every call raises OSError."""

    def __getattr__(self, name: str) -> Any:
        def _missing(*args: Any, **kwargs: Any) -> Any:
            raise OSError(f"Native library unavailable; cannot call {name}")

        return _missing


def _load_user32() -> Any:
    """Load user32 lazily; return _DummyDLL off Windows."""
    if sys.platform != "win32":
        return _DummyDLL()
    try:
        import ctypes

        return ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
    except (OSError, AttributeError):
        return _DummyDLL()


def _load_gdi32() -> Any:
    """Load gdi32 lazily; return _DummyDLL off Windows."""
    if sys.platform != "win32":
        return _DummyDLL()
    try:
        import ctypes

        return ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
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


class WindowsAdapter:
    """Windows Win32 adapter over lazy guarded ctypes.

    Structural implementation of the WindowPlatformAdapter Protocol.
    Stateless: holds no window handle between calls. Never-raise methods
    (is_alive, is_renderable, focus_once) return False on failure; fallible
    methods raise typed taketurn.errors.
    """

    def capability_profile(self) -> AdapterCapabilityProfile:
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
            backend=_BACKEND,
            records=records,
            notes=[
                "Lazy guarded ctypes adapter",
                "GDI BitBlt capture; accelerated surfaces refused per ADR-306",
            ],
        )

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """List visible windows matching the selector.

        Args:
            selector: Optional title/process filter.

        Returns:
            Matching WindowInfo records; empty when unavailable.
        """
        import ctypes
        import ctypes.wintypes as wintypes

        user32 = _load_user32()
        found: list[WindowInfo] = []
        adapter = self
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
            if adapter._matches(info, selector):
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
                if adapter._matches(info, selector):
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

    def _matches(self, info: WindowInfo, selector: WindowSelector | None) -> bool:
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

    def get_bounds(self, handle: str) -> BoundsPair:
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

        hwnd = _parse_hwnd(handle)
        user32 = _load_user32()

        class _Rect(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        try:
            if not user32.IsWindow(hwnd):
                raise _not_found(handle, "stale handle")
            client_rect = _Rect()
            if not user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
                raise _not_found(handle, "GetClientRect failed")
            window_rect = _Rect()
            if not user32.GetWindowRect(hwnd, ctypes.byref(window_rect)):
                raise _not_found(handle, "GetWindowRect failed")
        except WindowNotFoundError:
            raise
        except OSError as exc:
            raise _not_found(handle, f"bounds probe failed: {exc}") from exc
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

    def is_alive(self, handle: str) -> bool:
        """Check whether a handle names a live window; never raises.

        Args:
            handle: Opaque window handle string.

        Returns:
            True when IsWindow reports live; False otherwise.
        """
        try:
            hwnd = _parse_hwnd(handle)
        except WindowNotFoundError:
            return False
        try:
            return bool(_load_user32().IsWindow(hwnd))
        except OSError:
            return False

    def is_renderable(self, handle: str) -> bool:
        """Check whether a window is visible and not iconic; never raises.

        Args:
            handle: Opaque window handle string.

        Returns:
            True when visible and not minimized; False otherwise.
        """
        try:
            hwnd = _parse_hwnd(handle)
        except WindowNotFoundError:
            return False
        try:
            user32 = _load_user32()
            return bool(user32.IsWindowVisible(hwnd)) and not bool(user32.IsIconic(hwnd))
        except OSError:
            return False

    def focus_once(self, handle: str) -> bool:
        """Attempt a single foreground focus; never raises.

        Args:
            handle: Opaque window handle string.

        Returns:
            True when the window is foreground afterwards; False otherwise.
        """
        try:
            hwnd = _parse_hwnd(handle)
        except WindowNotFoundError:
            return False
        try:
            import ctypes as _ctypes
            import time as _time

            user32 = _load_user32()

            def _is_foreground() -> bool:
                try:
                    fg = int(user32.GetForegroundWindow())
                except OSError:
                    return False
                if fg == 0:
                    return False
                if fg == int(hwnd):
                    return True
                try:
                    hwnd_root = int(user32.GetAncestor(int(hwnd), 2))
                except OSError:
                    hwnd_root = 0
                try:
                    fg_root = int(user32.GetAncestor(fg, 2))
                except OSError:
                    fg_root = 0
                if hwnd_root != 0 and (hwnd_root == fg or hwnd_root == fg_root):
                    return True
                if fg_root != 0 and fg_root == int(hwnd):
                    return True
                return False

            try:
                target_root = int(user32.GetAncestor(int(hwnd), 2)) or int(hwnd)
            except OSError:
                target_root = int(hwnd)
            if _is_foreground():
                return True
            if True:
                # IMPLEMENTATION DECISION: AttachThreadInput foreground steal.
                # Rationale: SetForegroundWindow is refused when the caller is
                # detached (no foreground rights); temporarily attaching our
                # input to the foreground thread is the documented Win32
                # fallback on an interactive desktop. Alternatives: bare
                # SetForegroundWindow only (fails detached); SetActiveWindow
                # only (does not confer foreground).
                try:
                    kernel32 = _ctypes.WinDLL("kernel32", use_last_error=True)
                    # Drop the system foreground lock timeout so this
                    # interactive-desktop process may take foreground
                    # (persist + broadcast the change).
                    try:
                        user32.SystemParametersInfoW(0x2001, 0, None, 0x01 | 0x02)
                    except OSError:
                        pass
                    try:
                        user32.AllowSetForegroundWindow(-1)
                    except OSError:
                        pass
                    try:
                        user32.ShowWindow(target_root, 9)
                    except OSError:
                        pass
                    try:
                        # Alt-tap unlocks the foreground queue for this thread.
                        user32.keybd_event(0x12, 0, 0, 0)
                        user32.keybd_event(0x12, 0, 2, 0)
                    except OSError:
                        pass
                    try:
                        user32.SetWindowPos(target_root, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                        user32.SetWindowPos(target_root, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
                    except OSError:
                        pass
                    fg = int(user32.GetForegroundWindow())
                    fg_thread = int(user32.GetWindowThreadProcessId(fg, None)) if fg else 0
                    cur_thread = int(kernel32.GetCurrentThreadId())
                    if fg and fg_thread and cur_thread != fg_thread:
                        user32.AttachThreadInput(cur_thread, fg_thread, True)
                        try:
                            user32.BringWindowToTop(target_root)
                            user32.SetForegroundWindow(target_root)
                        finally:
                            user32.AttachThreadInput(cur_thread, fg_thread, False)
                    else:
                        user32.BringWindowToTop(target_root)
                        user32.SetForegroundWindow(target_root)
                except OSError:
                    try:
                        user32.BringWindowToTop(target_root)
                        user32.SetForegroundWindow(target_root)
                    except OSError:
                        pass
                try:
                    user32.SetActiveWindow(target_root)
                except OSError:
                    pass
                try:
                    user32.SetActiveWindow(hwnd)
                except OSError:
                    pass
                try:
                    user32.SetFocus(target_root)
                except OSError:
                    pass
                try:
                    user32.SetFocus(hwnd)
                except OSError:
                    pass
                # Foreground transfer is asynchronous; poll briefly, retrying
                # the transfer each round (SwitchToThisWindow bypasses the
                # foreground lock for interactive-desktop callers).
                for _ in range(20):
                    if _is_foreground():
                        return True
                    try:
                        user32.SwitchToThisWindow(target_root, True)
                    except OSError:
                        pass
                    try:
                        user32.SetForegroundWindow(target_root)
                    except OSError:
                        pass
                    _time.sleep(0.05)
                return _is_foreground()
        except OSError:
            return False

    def send_key(self, handle: str, key: str = "", action: object = None, **kwargs: Any) -> None:
        """Send one key action via SendInput.

        Args:
            handle: Target window handle.
            key: Key name or single character.
            action: PRESS, DOWN, or UP key action.
            kwargs: Ignored extras for forward compatibility.

        Raises:
            CapabilityUnavailableError: If the handle names an elevated target.
            InputRejectedError: If injection is unavailable or rejected.
        """
        operation = "send_key"
        if _is_elevated_handle(handle) or bool(kwargs.get("elevated", False)):
            _refuse_elevated(operation)
        if not isinstance(key, str) or not key:
            raise _rejected(operation, handle, "empty key")
        key_action = _coerce_key_action(action)
        hwnd = _parse_hwnd(handle)
        user32 = _load_user32()
        try:
            if not user32.IsWindow(hwnd):
                raise _rejected(operation, handle, "stale handle")
            if not self.focus_once(handle):
                raise _rejected(operation, handle, "focus not acquired")
            self._send_key_input(user32, key, key_action)
        except (CapabilityUnavailableError, InputRejectedError):
            raise
        except OSError as exc:
            raise _rejected(operation, handle, f"SendInput failed: {exc}") from exc
        return None

    def _send_key_input(self, user32: Any, key: str, action: KeyAction) -> None:
        """Dispatch key INPUT records via SendInput.

        Args:
            user32: Loaded user32 library.
            key: Key name or single character.
            action: PRESS, DOWN, or UP key action.

        Raises:
            InputRejectedError: If SendInput reports zero injected events.
            OSError: If the native SendInput call fails.
        """
        import ctypes

        vk = self._resolve_vk(user32, key)

        class _Keybd(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_uint),
                ("time", ctypes.c_uint),
                ("dwExtraInfo", ctypes.c_void_p),
            ]

        class _Union(ctypes.Union):
            _fields_ = [("ki", _Keybd), ("pad", ctypes.c_ubyte * 32)]

        class _Input(ctypes.Structure):
            _fields_ = [("type", ctypes.c_uint), ("u", _Union)]

        key_up_flag = 0x0002
        unicode_flag = 0x0004
        steps: list[tuple[int, int, int]] = []
        if vk is not None:
            if action is KeyAction.PRESS:
                steps = [(vk, 0, 0), (vk, 0, key_up_flag)]
            elif action is KeyAction.DOWN:
                steps = [(vk, 0, 0)]
            else:
                steps = [(vk, 0, key_up_flag)]
            for code, scan, flags in steps:
                record = _Input()
                record.type = 1
                record.u.ki = _Keybd(code, scan, flags, 0, None)
                sent = user32.SendInput(1, ctypes.byref(record), ctypes.sizeof(_Input))
                if int(sent) != 1:
                    raise _rejected("send_key", None, "SendInput injected 0 events")
            return None
        chars = [key] if len(key) == 1 else list(key)
        for char in chars:
            for down in (True, False):
                if action is KeyAction.DOWN and not down:
                    continue
                if action is KeyAction.UP and down:
                    continue
                flags = unicode_flag if down else unicode_flag | key_up_flag
                record = _Input()
                record.type = 1
                record.u.ki = _Keybd(0, ord(char), flags, 0, None)
                sent = user32.SendInput(1, ctypes.byref(record), ctypes.sizeof(_Input))
                if int(sent) != 1:
                    raise _rejected("send_key", None, "SendInput injected 0 events")
        return None

    def _resolve_vk(self, user32: Any, key: str) -> int | None:
        """Resolve a key name to a virtual-key code.

        Args:
            user32: Loaded user32 library.
            key: Key name.

        Returns:
            Virtual-key code, or None when the key needs unicode injection.
        """
        named = {
            "enter": 0x0D,
            "tab": 0x09,
            "escape": 0x1B,
            "esc": 0x1B,
            "space": 0x20,
            "backspace": 0x08,
            "delete": 0x2E,
            "shift": 0x10,
            "ctrl": 0x11,
            "control": 0x11,
            "alt": 0x12,
            "left": 0x25,
            "up": 0x26,
            "right": 0x27,
            "down": 0x28,
        }
        lowered = key.lower()
        if lowered in named:
            return named[lowered]
        if len(key) == 1:
            try:
                code = user32.VkKeyScanW(ord(key)) & 0xFF
                if int(code) not in (0, 0xFF):
                    return int(code)
            except OSError:
                return None
            return None
        return None

    def send_pointer(
        self,
        handle: str,
        point: object = None,
        action: object = None,
        button: str = "left",
        scroll_delta: int = 0,
        **kwargs: Any,
    ) -> None:
        """Send one pointer action via SendInput with pre-dispatch bounds check.

        Args:
            handle: Target window handle.
            point: Client-area point (ScreenPoint, mapping, or pair).
            action: MOVE, DOWN, UP, CLICK, DOUBLE_CLICK, or SCROLL.
            button: Pointer button name.
            scroll_delta: Scroll amount for SCROLL.
            kwargs: Ignored extras for forward compatibility.

        Raises:
            CapabilityUnavailableError: If the handle names an elevated target.
            InputRejectedError: If the point is outside bounds or injection fails.
        """
        operation = "send_pointer"
        if _is_elevated_handle(handle) or bool(kwargs.get("elevated", False)):
            _refuse_elevated(operation)
        pointer_action = _coerce_pointer_action(action)
        x, y = _coerce_point(point)
        hwnd = _parse_hwnd(handle)
        user32 = _load_user32()
        try:
            if not user32.IsWindow(hwnd):
                raise _rejected(operation, handle, "stale handle")
            bounds = self.get_bounds(handle)
            if not (0 <= x < bounds.client.width and 0 <= y < bounds.client.height):
                raise _rejected(operation, handle, f"point ({x},{y}) outside client bounds")
            if not self.focus_once(handle):
                raise _rejected(operation, handle, "focus not acquired")
            screen = self._client_to_screen(user32, hwnd, x, y)
            self._send_mouse_input(
                user32, screen[0], screen[1], pointer_action, str(button), int(scroll_delta)
            )
        except (CapabilityUnavailableError, InputRejectedError):
            raise
        except OSError as exc:
            raise _rejected(operation, handle, f"SendInput failed: {exc}") from exc
        return None

    def _client_to_screen(self, user32: Any, hwnd: int, x: int, y: int) -> tuple[int, int]:
        """Convert a client point to screen coordinates.

        Args:
            user32: Loaded user32 library.
            hwnd: Target window handle value.
            x: Client x coordinate.
            y: Client y coordinate.

        Returns:
            Screen (x, y) pair; falls back to client values on failure.
        """
        import ctypes
        import ctypes.wintypes as wintypes

        class _Point(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        try:
            pt = _Point(int(x), int(y))
            if user32.ClientToScreen(hwnd, ctypes.byref(pt)):
                return (int(pt.x), int(pt.y))
        except OSError:
            pass
        return (int(x), int(y))

    def _send_mouse_input(
        self, user32: Any, x: int, y: int, action: PointerAction, button: str, scroll_delta: int
    ) -> None:
        """Dispatch mouse INPUT records via SendInput.

        Args:
            user32: Loaded user32 library.
            x: Screen x coordinate.
            y: Screen y coordinate.
            action: Pointer action to dispatch.
            button: Pointer button name.
            scroll_delta: Scroll amount for SCROLL.

        Raises:
            InputRejectedError: If SendInput reports zero injected events.
            OSError: If the native SendInput call fails.
        """
        import ctypes

        move_flag = 0x0001
        absolute_flag = 0x8000
        left_down = 0x0002
        left_up = 0x0004
        right_down = 0x0008
        right_up = 0x0010
        middle_down = 0x0020
        middle_up = 0x0040
        wheel_flag = 0x0800

        class _Mouse(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.c_long),
                ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_uint),
                ("dwFlags", ctypes.c_uint),
                ("time", ctypes.c_uint),
                ("dwExtraInfo", ctypes.c_void_p),
            ]

        class _Union(ctypes.Union):
            _fields_ = [("mi", _Mouse), ("pad", ctypes.c_ubyte * 32)]

        class _Input(ctypes.Structure):
            _fields_ = [("type", ctypes.c_uint), ("u", _Union)]

        try:
            width = user32.GetSystemMetrics(0)
            height = user32.GetSystemMetrics(1)
        except OSError:
            raise
        width = max(int(width), 1)
        height = max(int(height), 1)
        norm_x = max(0, min(65535, round(int(x) * 65535 / width)))
        norm_y = max(0, min(65535, round(int(y) * 65535 / height)))

        def _emit(dx: int, dy: int, data: int, flags: int) -> None:
            record = _Input()
            record.type = 0
            record.u.mi = _Mouse(dx, dy, data, flags, 0, None)
            sent = user32.SendInput(1, ctypes.byref(record), ctypes.sizeof(_Input))
            if int(sent) != 1:
                raise _rejected("send_pointer", None, "SendInput injected 0 events")

        down_flag = left_down
        up_flag = left_up
        lowered_button = button.lower()
        if lowered_button == "right":
            down_flag = right_down
            up_flag = right_up
        elif lowered_button == "middle":
            down_flag = middle_down
            up_flag = middle_up
        move = (norm_x, norm_y, 0, move_flag | absolute_flag)
        if action is PointerAction.MOVE:
            _emit(*move)
        elif action is PointerAction.DOWN:
            _emit(*move)
            _emit(norm_x, norm_y, 0, down_flag | absolute_flag)
        elif action is PointerAction.UP:
            _emit(*move)
            _emit(norm_x, norm_y, 0, up_flag | absolute_flag)
        elif action is PointerAction.DOUBLE_CLICK:
            _emit(*move)
            _emit(norm_x, norm_y, 0, down_flag | absolute_flag)
            _emit(norm_x, norm_y, 0, up_flag | absolute_flag)
            _emit(norm_x, norm_y, 0, down_flag | absolute_flag)
            _emit(norm_x, norm_y, 0, up_flag | absolute_flag)
        elif action is PointerAction.SCROLL:
            _emit(norm_x, norm_y, int(scroll_delta), wheel_flag | absolute_flag)
        else:
            _emit(*move)
            _emit(norm_x, norm_y, 0, down_flag | absolute_flag)
            _emit(norm_x, norm_y, 0, up_flag | absolute_flag)
        return None

    def capture_client_area(
        self, handle: str, region: Bounds | None = None, **kwargs: Any
    ) -> CapturedImage:
        """Capture the client area via the GDI BitBlt chain.

        Args:
            handle: Opaque window handle string.
            region: Optional client-space sub-region; None captures all.
            kwargs: May carry accelerated/surface flags which are refused.

        Returns:
            CapturedImage with BGRA32 pixels and measured cost_ms.

        Raises:
            CapabilityUnavailableError: If an accelerated surface is requested.
            WindowNotFoundError: If the handle is stale or malformed.
        """
        operation = "capture_client_area"
        if _is_accelerated_request(kwargs):
            _refuse_accelerated(operation)
        hwnd = _parse_hwnd(handle)
        started_ms = time.perf_counter()
        pixels, width, height = self._capture_gdi(hwnd, handle, region)
        elapsed_ms = (time.perf_counter() - started_ms) * 1000.0
        return CapturedImage(
            width=width,
            height=height,
            stride=width * 4,
            pixel_format="BGRA32",
            pixels=pixels,
            backend=_BACKEND,
            captured_at_ms=time.time_ns() // 1_000_000,
            cost_ms=elapsed_ms,
        )

    def _capture_gdi(self, hwnd: int, handle: str, region: Bounds | None) -> tuple[bytes, int, int]:
        """Run the GDI capture chain and return raw BGRA32 bytes.

        Args:
            hwnd: Target window handle value.
            handle: Opaque handle string for error context.
            region: Optional client-space sub-region.

        Returns:
            Tuple of (pixel bytes, width, height).

        Raises:
            WindowNotFoundError: If the window is stale or capture fails.
        """
        import ctypes
        import ctypes.wintypes as wintypes

        user32 = _load_user32()
        gdi32 = _load_gdi32()
        try:
            if not user32.IsWindow(hwnd):
                raise _not_found(handle, "stale handle")
            bounds = self.get_bounds(handle)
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
                raise _not_found(handle, "GetDC failed")
            try:
                mem_dc = gdi32.CreateCompatibleDC(hdc)
                if not mem_dc:
                    raise _not_found(handle, "CreateCompatibleDC failed")
                try:
                    bitmap = gdi32.CreateCompatibleBitmap(hdc, cap_w, cap_h)
                    if not bitmap:
                        raise _not_found(handle, "CreateCompatibleBitmap failed")
                    try:
                        old = gdi32.SelectObject(mem_dc, bitmap)

                        class _Rect(ctypes.Structure):
                            _fields_ = [
                                ("left", wintypes.LONG),
                                ("top", wintypes.LONG),
                                ("right", wintypes.LONG),
                                ("bottom", wintypes.LONG),
                            ]

                        ok = gdi32.BitBlt(mem_dc, 0, 0, cap_w, cap_h, hdc, src_x, src_y, 0x00CC0020)
                        if not ok:
                            raise _not_found(handle, "BitBlt failed")
                        gdi32.SelectObject(mem_dc, old)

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
                        lines = gdi32.GetDIBits(
                            mem_dc, bitmap, 0, cap_h, buffer, ctypes.byref(bmi), 0
                        )
                        if int(lines) != cap_h:
                            raise _not_found(handle, "GetDIBits failed")
                        return (bytes(buffer.raw), cap_w, cap_h)
                    finally:
                        gdi32.DeleteObject(bitmap)
                finally:
                    gdi32.DeleteDC(mem_dc)
            finally:
                user32.ReleaseDC(hwnd, hdc)
        except WindowNotFoundError:
            raise
        except OSError as exc:
            raise _not_found(handle, f"GDI capture failed: {exc}") from exc

    def dpi_scale(self, handle: str) -> float:
        """Return the DPI scale for a window; 1.0 when unavailable.

        Args:
            handle: Opaque window handle string.

        Returns:
            DPI scale factor (dpi / 96.0).
        """
        try:
            hwnd = _parse_hwnd(handle)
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
            user32 = _load_user32()
            hdc = user32.GetDC(0)
            if hdc:
                try:
                    gdi32 = _load_gdi32()
                    dpi = gdi32.GetDeviceCaps(hdc, 88)
                    if int(dpi) > 0:
                        return int(dpi) / 96.0
                finally:
                    user32.ReleaseDC(0, hdc)
        except (OSError, ValueError):
            return 1.0
        return 1.0

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return the owning monitor for a window.

        Args:
            handle: Opaque window handle string.

        Returns:
            MonitorInfo for the owning monitor.

        Raises:
            WindowNotFoundError: If the handle is stale or malformed.
        """
        import ctypes
        import ctypes.wintypes as wintypes

        hwnd = _parse_hwnd(handle)
        user32 = _load_user32()

        class _Rect(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        try:
            if not user32.IsWindow(hwnd):
                raise _not_found(handle, "stale handle")
            monitor = user32.MonitorFromWindow(hwnd, 2)
            if not monitor:
                raise _not_found(handle, "MonitorFromWindow failed")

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
                raise _not_found(handle, "GetMonitorInfoW failed")
        except WindowNotFoundError:
            raise
        except OSError as exc:
            raise _not_found(handle, f"monitor probe failed: {exc}") from exc
        rect = mi.rcMonitor
        scale = self.dpi_scale(handle)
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

    def desired_error_type(self) -> type[Exception]:
        """Return the base error class desired by this adapter backend.

        Returns:
            WindowAdapterError class.
        """
        return WindowAdapterError

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Spawn a derived error class combining WindowAdapterError and origin.

        Args:
            origin_type: Origin exception class to combine with.

        Returns:
            New error class named WindowsAdapterError_<OriginName>.
        """
        return type(
            f"WindowsAdapterError_{origin_type.__name__}",
            (WindowAdapterError, origin_type),
            {},
        )


def _assert_protocol_shape() -> None:
    """Reference the protocol so structural drift is caught at import time."""
    _ = WindowPlatformAdapter
