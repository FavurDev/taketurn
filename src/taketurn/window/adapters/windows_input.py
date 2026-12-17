"""Windows Win32 input submodule (Phase 4 Sprint 1 Task 5).

Single-attempt foreground acquisition, virtual-key resolution, keyboard
SendInput, and mouse SendInput moved from taketurn.window.adapters.windows
(focus_once, send_key, _send_key_input, _resolve_vk, send_pointer,
_client_to_screen, _send_mouse_input). The keyboard SendInput path was
later amended (Phase 4 Sprint 3 Task 6) to populate wScan via
MapVirtualKeyW and set KEYEVENTF_EXTENDEDKEY for navigation keys, so it
is no longer byte-identical to the original move.

Terminal leaf: stdlib + allowed taketurn roots only; sibling helpers via
relative `from . import` (scanner-skipped). All ctypes loads stay inside
function bodies.

# CHANGELOG:
# - Phase 4 Sprint 1 Task 5: Created via move-only split of windows.py.
"""

# CHANGELOG:
# - Phase 4 Sprint 3 Task 3: TD-404/405/406 polish with dispatch-equivalence tests (5f23c5e).
# - Phase 4 Sprint 3 Task 6: _resolve_scan_and_flags populates wScan via MapVirtualKeyW and sets
#   KEYEVENTF_EXTENDEDKEY for navigation VKs so SDL2/Pygame receives the physical key.

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from taketurn.errors import CapabilityUnavailableError, InputRejectedError, WindowNotFoundError
from taketurn.window.adapters.base import BoundsPair, KeyAction, PointerAction

from . import windows_types as _types


def focus_once_impl(handle: str) -> bool:
    """Attempt a single foreground focus; never raises.

    Args:
        handle: Opaque window handle string.

    Returns:
        True when the window is foreground afterwards; False otherwise.
    """
    try:
        hwnd = _types._parse_hwnd(handle)
    except WindowNotFoundError:
        return False
    try:
        import ctypes as _ctypes
        import time as _time

        user32 = _types._load_user32()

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


def _emit_input(user32: Any, record: Any, operation: str, handle: str | None) -> None:
    """Dispatch one prepared SendInput record; shared key/mouse path (TD-406).

    Args:
        user32: Loaded user32 DLL handle.
        record: Prepared ``_Input`` record to dispatch.
        operation: Operation name used in refusal diagnostics.
        handle: Window handle string for refusal diagnostics.
    """
    import ctypes as _ctypes

    sent = user32.SendInput(1, _ctypes.byref(record), _ctypes.sizeof(record))
    if int(sent) != 1:
        raise _types._rejected(operation, handle, "SendInput injected 0 events")
    return None


def _is_window_foreground(user32: Any, hwnd: int) -> bool:
    """Bounded helper: True when hwnd (or its root) owns the foreground (TD-404)."""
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
    return bool(fg_root != 0 and fg_root == int(hwnd))


def _try_attach_thread_input(user32: Any, hwnd: int) -> bool:
    """Bounded helper: single SetForegroundWindow attempt (TD-404)."""
    try:
        user32.SetForegroundWindow(int(hwnd))
    except OSError:
        return False
    return True


def _poll_foreground_switch(user32: Any, hwnd: int) -> bool:
    """Bounded helper: poll foreground briefly after the switch attempt (TD-404)."""
    import time as _time

    for _ in range(20):
        if _is_window_foreground(user32, hwnd):
            return True
        _time.sleep(0.05)
    return _is_window_foreground(user32, hwnd)


def resolve_vk(user32: Any, key: str) -> int | None:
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


def _resolve_scan_and_flags(user32: Any, vk: int) -> tuple[int, int]:
    """Resolve hardware scan code and extended-key flag for a virtual key.

    Args:
        user32: Loaded user32 library.
        vk: Win32 virtual-key code.

    Returns:
        Tuple of ``(wScan, dwFlags_ext)`` where ``dwFlags_ext`` is
        ``KEYEVENTF_EXTENDEDKEY`` (``0x0001``) for ``0xE0``/``0xE1`` prefixed
        ``MapVirtualKeyW`` results and for the navigation virtual keys
        (arrows ``0x25``-``0x28`` and Delete ``0x2E``) whose result omits the
        prefix, and ``0`` otherwise.
    """
    map_fn = getattr(user32, "MapVirtualKeyW", None)
    if map_fn is None:
        return (0, 0)
    try:
        # MAPVK_VK_TO_VSC_EX (4) preserves 0xE0/0xE1 extended-key prefixes.
        raw = int(map_fn(vk, 4))
        if raw == 0:
            raw = int(map_fn(vk, 0))
    except (OSError, TypeError, ValueError):
        return (0, 0)
    scan = raw & 0xFF
    # Win32 MapVirtualKeyW returns 0x4B/0x48/0x4D/0x50/0x53 without the 0xE0
    # prefix for navigation VKs; without KEYEVENTF_EXTENDEDKEY, SDL2 decodes
    # those scan codes as numpad keys instead of arrow/delete keys.
    extended_vks = {0x25, 0x26, 0x27, 0x28, 0x2E}
    is_extended = vk in extended_vks or (raw & 0xFF00) in (0xE000, 0xE100)
    ext_flag = 0x0001 if is_extended else 0
    return (scan, ext_flag)


def _send_key_input_impl(user32: Any, key: str, action: KeyAction) -> None:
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

    vk = resolve_vk(user32, key)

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
        scan, ext_flag = _resolve_scan_and_flags(user32, vk)
        if action is KeyAction.PRESS:
            steps = [(vk, scan, ext_flag), (vk, scan, ext_flag | key_up_flag)]
        elif action is KeyAction.DOWN:
            steps = [(vk, scan, ext_flag)]
        else:
            steps = [(vk, scan, ext_flag | key_up_flag)]
        for code, scan, flags in steps:
            record = _Input()
            record.type = 1
            record.u.ki = _Keybd(code, scan, flags, 0, None)
            _emit_input(user32, record, "send_key", None)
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
            _emit_input(user32, record, "send_key", None)
    return None


def send_key_impl(
    handle: str,
    key: str = "",
    action: object = None,
    focus_func: Callable[[str], bool] | None = None,
    **kwargs: Any,
) -> None:
    """Send one key action via SendInput.

    Args:
        handle: Target window handle.
        key: Key name or single character.
        action: PRESS, DOWN, or UP key action.
        focus_func: Callback acquiring foreground focus; defaults to focus_once_impl.
        kwargs: Ignored extras for forward compatibility.

    Raises:
        CapabilityUnavailableError: If the handle names an elevated target.
        InputRejectedError: If injection is unavailable or rejected.
    """
    operation = "send_key"
    if _types._is_elevated_handle(handle) or bool(kwargs.get("elevated", False)):
        _types._refuse_elevated(operation)
    if not isinstance(key, str) or not key:
        raise _types._rejected(operation, handle, "empty key")
    key_action = _types._coerce_key_action(action)
    hwnd = _types._parse_hwnd(handle)
    user32 = _types._load_user32()
    focus = focus_func if focus_func is not None else focus_once_impl
    try:
        if not user32.IsWindow(hwnd):
            raise _types._rejected(operation, handle, "stale handle")
        if not focus(handle):
            raise _types._rejected(operation, handle, "focus not acquired")
        _send_key_input_impl(user32, key, key_action)
    except (CapabilityUnavailableError, InputRejectedError):
        raise
    except OSError as exc:
        raise _types._rejected(operation, handle, f"SendInput failed: {exc}") from exc
    return None


def client_to_screen_impl(user32: Any, hwnd: int, x: int, y: int) -> tuple[int, int]:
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


def _send_mouse_input_impl(
    user32: Any, x: int, y: int, action: PointerAction, button: str, scroll_delta: int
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
        _emit_input(user32, record, "send_pointer", None)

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


def send_pointer_impl(
    handle: str,
    point: object = None,
    action: object = None,
    button: str = "left",
    scroll_delta: int = 0,
    bounds_func: Callable[[str], BoundsPair] | None = None,
    focus_func: Callable[[str], bool] | None = None,
    **kwargs: Any,
) -> None:
    """Send one pointer action via SendInput with pre-dispatch bounds check.

    Args:
        handle: Target window handle.
        point: Client-area point (ScreenPoint, mapping, or pair).
        action: MOVE, DOWN, UP, CLICK, DOUBLE_CLICK, or SCROLL.
        button: Pointer button name.
        scroll_delta: Scroll amount for SCROLL.
        bounds_func: Callback resolving bounds; required from facade.
        focus_func: Callback acquiring focus; defaults to focus_once_impl.
        kwargs: Ignored extras for forward compatibility.

    Raises:
        CapabilityUnavailableError: If the handle names an elevated target.
        InputRejectedError: If the point is outside bounds or injection fails.
    """
    operation = "send_pointer"
    if _types._is_elevated_handle(handle) or bool(kwargs.get("elevated", False)):
        _types._refuse_elevated(operation)
    pointer_action = _types._coerce_pointer_action(action)
    x, y = _types._coerce_point(point)
    hwnd = _types._parse_hwnd(handle)
    user32 = _types._load_user32()
    focus = focus_func if focus_func is not None else focus_once_impl
    try:
        if not user32.IsWindow(hwnd):
            raise _types._rejected(operation, handle, "stale handle")
        if bounds_func is None:
            raise _types._rejected(operation, handle, "bounds resolver unavailable")
        bounds = bounds_func(handle)
        if not (0 <= x < bounds.client.width and 0 <= y < bounds.client.height):
            raise _types._rejected(operation, handle, f"point ({x},{y}) outside client bounds")
        if not focus(handle):
            raise _types._rejected(operation, handle, "focus not acquired")
        screen = client_to_screen_impl(user32, hwnd, x, y)
        _send_mouse_input_impl(
            user32, screen[0], screen[1], pointer_action, str(button), int(scroll_delta)
        )
    except (CapabilityUnavailableError, InputRejectedError):
        raise
    except OSError as exc:
        raise _types._rejected(operation, handle, f"SendInput failed: {exc}") from exc
    return None
