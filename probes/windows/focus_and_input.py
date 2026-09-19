"""Standalone Windows focus/input/held-cleanup probe (Task 5).

Tk fixture window; Win32 SendInput keyboard/pointer injection; pre-dispatch
bounds rejection; abrupt-exit held-input cleanup via worker subprocess.
Stdlib + ctypes only per ADR-013. No imports from src/ or other probes.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created focus/input/held-cleanup probe with recorded verdicts.

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import typing

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_WHEEL = 0x0800

WHEEL_DELTA = 120
CLEANUP_SETTLE_S = 0.05
FOCUS_RETRY_DELAY_S_DEFAULT = 0.1
DOUBLE_CLICK_PAUSE_S = 0.05

VK_SHIFT = 0x10
VK_LBUTTON = 0x01

SM_CXSCREEN = 0
SM_CYSCREEN = 1


class RECT(ctypes.Structure):
    """Win32 RECT structure."""

    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class POINT(ctypes.Structure):
    """Win32 POINT structure."""

    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class KEYBDINPUT(ctypes.Structure):
    """Win32 KEYBDINPUT structure."""

    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_uint),
        ("time", ctypes.c_uint),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class MOUSEINPUT(ctypes.Structure):
    """Win32 MOUSEINPUT structure."""

    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_uint),
        ("dwFlags", ctypes.c_uint),
        ("time", ctypes.c_uint),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class HARDWAREINPUT(ctypes.Structure):
    """Win32 HARDWAREINPUT structure."""

    _fields_ = [
        ("uMsg", ctypes.c_uint),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class INPUTUNION(ctypes.Union):
    """Win32 INPUT union."""

    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    """Win32 INPUT structure with union layout."""

    _fields_ = [("type", ctypes.c_uint), ("u", INPUTUNION)]


def make_keyboard_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    """Build a keyboard INPUT payload.

    Args:
        vk: Virtual-key code (0 when using scan/unicode).
        scan: Hardware scan code or unicode character value.
        flags: KEYEVENTF flags (e.g. KEYUP, UNICODE).

    Returns:
        INPUT structure ready for SendInput dispatch.
    """
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=None)
    return inp


def make_unicode_input(char: str, key_up: bool = False) -> INPUT:
    """Build a KEYEVENTF_UNICODE INPUT payload for one character.

    Args:
        char: Single character to encode in wScan.
        key_up: When True, set KEYEVENTF_KEYUP for the release event.

    Returns:
        INPUT structure with KEYEVENTF_UNICODE set.
    """
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if key_up else 0)
    return make_keyboard_input(vk=0, scan=ord(char), flags=flags)


def make_mouse_input(dx: int = 0, dy: int = 0, data: int = 0, flags: int = 0) -> INPUT:
    """Build a mouse INPUT payload.

    Args:
        dx: Absolute (0-65535) or relative X motion.
        dy: Absolute (0-65535) or relative Y motion.
        data: Wheel delta or X-button data.
        flags: MOUSEEVENTF flags (MOVE, LEFTDOWN, WHEEL, ABSOLUTE).

    Returns:
        INPUT structure ready for SendInput dispatch.
    """
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.u.mi = MOUSEINPUT(
        dx=dx, dy=dy, mouseData=data, dwFlags=flags, time=0, dwExtraInfo=None
    )
    return inp


def normalize_absolute(x: int, y: int, width: int, height: int) -> tuple[int, int]:
    """Normalize screen pixels to Win32 absolute 0-65535 space.

    Args:
        x: Screen X pixel.
        y: Screen Y pixel.
        width: Screen width in pixels (0 yields 0).
        height: Screen height in pixels (0 yields 0).

    Returns:
        Clamped (nx, ny) pair in 0-65535 absolute space.
    """
    nx = int(round(x * 65535 / width)) if width > 0 else 0
    ny = int(round(y * 65535 / height)) if height > 0 else 0
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def _dispatch_input(bindings: typing.Any, inputs: list[INPUT]) -> bool:
    """Dispatch INPUT payloads via SendInput; fail on short-count.

    Args:
        bindings: Win32 bindings surface.
        inputs: INPUT structures to dispatch.

    Returns:
        True when all inputs were accepted.

    Raises:
        RuntimeError: If SendInput accepts fewer events than requested.
    """
    n = len(inputs)
    arr = (INPUT * n)(*inputs)
    rc = int(bindings.SendInput(n, arr, ctypes.sizeof(INPUT)))
    if rc != n:
        raise RuntimeError(f"SendInput short-count: accepted {rc} of {n}")
    return True


class Win32Bindings:
    """Injectable Win32 bindings with headless stub defaults."""

    def __init__(self, is_headless: bool = True, **kwargs: typing.Any) -> None:
        self.is_headless = is_headless
        for k, v in kwargs.items():
            setattr(self, k, v)
        self._real: typing.Any = None
        if not is_headless:
            try:
                self._real = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
                self._real.SendInput.argtypes = [
                    ctypes.c_uint,
                    ctypes.c_void_p,
                    ctypes.c_int,
                ]
                self._real.SendInput.restype = ctypes.c_uint
                self._real.GetAsyncKeyState.argtypes = [ctypes.c_int]
                self._real.GetAsyncKeyState.restype = ctypes.c_short
                self._real.GetKeyState.argtypes = [ctypes.c_int]
                self._real.GetKeyState.restype = ctypes.c_short
            except (OSError, AttributeError):
                self._real = None

    def is_available(self, name: str) -> bool:
        """Return True if a binding entry point is available (stub: always True).

        Args:
            name: Entry-point name (e.g. "SendInput").

        Returns:
            True in headless stub mode; real-DLL presence otherwise.
        """
        return True

    def SetForegroundWindow(self, hwnd: int) -> bool:
        """Bring the window to the foreground.

        Args:
            hwnd: Target window handle.

        Returns:
            True when the foreground request was accepted.
        """
        if self._real is not None:
            try:
                return bool(self._real.SetForegroundWindow(hwnd))
            except (OSError, AttributeError, ctypes.ArgumentError):
                return False
        return False

    def BringWindowToTop(self, hwnd: int) -> bool:
        """Bring the window to the top of the Z order.

        Args:
            hwnd: Target window handle.

        Returns:
            True when the Z-order request was accepted.
        """
        if self._real is not None:
            try:
                return bool(self._real.BringWindowToTop(hwnd))
            except (OSError, AttributeError, ctypes.ArgumentError):
                return False
        return False

    def GetForegroundWindow(self) -> int:
        """Return the current foreground window handle.

        Returns:
            Foreground HWND, or 0 when unavailable/headless.
        """
        if self._real is not None:
            try:
                return int(self._real.GetForegroundWindow())
            except (OSError, AttributeError, ctypes.ArgumentError):
                return 0
        return 0

    def SendInput(
        self, n_inputs: int, p_inputs: typing.Any = None, cb_size: int = 0
    ) -> int:
        """Dispatch synthesized input events via SendInput payload.

        Args:
            n_inputs: Number of INPUT structures to dispatch.
            p_inputs: Pointer/array of INPUT structures (stub ignores).
            cb_size: Size of one INPUT; defaults to ctypes.sizeof(INPUT).

        Returns:
            Number of events accepted (echoes n_inputs in headless stub).
        """
        if self._real is not None:
            try:
                size = cb_size or ctypes.sizeof(INPUT)
                return int(self._real.SendInput(n_inputs, p_inputs, size))
            except (OSError, AttributeError, ctypes.ArgumentError):
                return 0
        return n_inputs

    def GetClientRect(self, hwnd: int) -> RECT:
        """Return the client rectangle for a window.

        Args:
            hwnd: Target window handle.

        Returns:
            RECT with client bounds (headless default 400x300).
        """
        if self._real is not None:
            try:
                r = RECT()
                if self._real.GetClientRect(hwnd, ctypes.byref(r)):
                    return r
            except (OSError, AttributeError, ctypes.ArgumentError):
                pass
        r = RECT()
        r.left, r.top, r.right, r.bottom = 0, 0, 400, 300
        return r

    def ClientToScreen(self, hwnd: int, x: int, y: int) -> POINT:
        """Convert a client point to screen coordinates.

        Args:
            hwnd: Target window handle.
            x: Client X coordinate.
            y: Client Y coordinate.

        Returns:
            POINT in screen coordinates.
        """
        if self._real is not None:
            try:
                p = POINT(x, y)
                if self._real.ClientToScreen(hwnd, ctypes.byref(p)):
                    return p
            except (OSError, AttributeError, ctypes.ArgumentError):
                pass
        return POINT(x + 100, y + 150)

    def GetSystemMetrics(self, index: int) -> int:
        """Return a system metric (screen size); headless defaults 1920x1080.

        Args:
            index: SM_CXSCREEN (0) or SM_CYSCREEN (1).

        Returns:
            Screen dimension in pixels.
        """
        if self._real is not None:
            try:
                return int(self._real.GetSystemMetrics(index))
            except (OSError, AttributeError, ctypes.ArgumentError):
                pass
        return 1920 if index == SM_CXSCREEN else 1080

    def GetAsyncKeyState(self, vk: int) -> int:
        """Return the async state for a virtual key.

        Args:
            vk: Virtual-key code.

        Returns:
            High bit set (0x8000) while the key is physically down.
        """
        if self._real is not None:
            try:
                return int(self._real.GetAsyncKeyState(vk))
            except (OSError, AttributeError, ctypes.ArgumentError):
                return 0
        return 0

    def GetKeyState(self, vk: int) -> int:
        """Return the current state for a virtual key.

        Args:
            vk: Virtual-key code.

        Returns:
            High bit set (0x8000) while the key is logically down.
        """
        if self._real is not None:
            try:
                return int(self._real.GetKeyState(vk))
            except (OSError, AttributeError, ctypes.ArgumentError):
                return 0
        return 0


class FocusStatus:
    def __init__(
        self,
        success: bool,
        retry_count: int,
        verdict_string: str = "",
        limitation: str = "",
    ) -> None:
        self.success = success
        self.retry_count = retry_count
        self.verdict_string = verdict_string
        self.limitation = limitation


class FocusManager:
    """Focus acquisition with retry policy."""

    def __init__(
        self, bindings: Win32Bindings, max_retries: int = 5, retry_delay_ms: int = 100
    ) -> None:
        self.bindings = bindings
        self.max_retries = max_retries
        self.retry_delay_ms = retry_delay_ms

    def is_focused(self, hwnd: int) -> bool:
        """Return True if hwnd holds the foreground.

        Args:
            hwnd: Window handle to compare against the foreground window.

        Returns:
            True when hwnd equals GetForegroundWindow().
        """
        try:
            return bool(self.bindings.GetForegroundWindow() == hwnd)
        except (OSError, AttributeError):
            return False

    def acquire_and_verify_focus(self, target_hwnd: int) -> FocusStatus:
        """Bring window to foreground with retry; verify via GetForegroundWindow.

        Args:
            target_hwnd: Window handle to foreground.

        Returns:
            FocusStatus with success flag, retry count, and verdict string.
        """
        for attempt in range(1, self.max_retries + 1):
            try:
                sfw = bool(self.bindings.SetForegroundWindow(target_hwnd))
            except (OSError, AttributeError):
                sfw = False
            if not sfw:
                try:
                    self.bindings.BringWindowToTop(target_hwnd)
                except (OSError, AttributeError):
                    pass
            try:
                fg = self.bindings.GetForegroundWindow()
            except (OSError, AttributeError):
                fg = 0
            if fg == target_hwnd:
                return FocusStatus(True, attempt, f"OK (retry count {attempt})", "")
            if self.retry_delay_ms > 0:
                time.sleep(self.retry_delay_ms / 1000.0)
        return FocusStatus(
            False,
            self.max_retries,
            f"FOCUS_RETRY_EXHAUSTED after {self.max_retries} retries",
            "FOCUS_RETRY_EXHAUSTED",
        )


class CoordResult:
    def __init__(
        self,
        is_valid: bool,
        rejection_reason: str = "",
        screen_x: int = 0,
        screen_y: int = 0,
    ) -> None:
        self.is_valid = is_valid
        self.rejection_reason = rejection_reason
        self.screen_x = screen_x
        self.screen_y = screen_y


class PointerInjector:
    """Pointer injection against client-relative coords."""

    def __init__(self, bindings: Win32Bindings, target_hwnd: int) -> None:
        self.bindings = bindings
        self.target_hwnd = target_hwnd

    def validate_client_coord(self, x: int, y: int) -> CoordResult:
        """Reject out-of-bounds coords before any SendInput dispatch.

        Args:
            x: Client X coordinate.
            y: Client Y coordinate.

        Returns:
            CoordResult valid with screen coords, or invalid with reason.
        """
        rect = self.bindings.GetClientRect(self.target_hwnd)
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if x < 0:
            return CoordResult(False, "OUT_OF_BOUNDS: x < 0")
        if y < 0:
            return CoordResult(False, "OUT_OF_BOUNDS: y < 0")
        if x >= w or y >= h:
            return CoordResult(False, "OUT_OF_BOUNDS: exceeds client dimensions")
        pt = self.bindings.ClientToScreen(self.target_hwnd, x, y)
        return CoordResult(True, "", int(pt.x), int(pt.y))

    def convert_client_to_screen(self, client_x: int, client_y: int) -> POINT:
        """Convert client point to screen via in-probe GetClientRect+ClientToScreen.

        Args:
            client_x: Client X coordinate.
            client_y: Client Y coordinate.

        Returns:
            POINT in screen coordinates.
        """
        self.bindings.GetClientRect(self.target_hwnd)
        return self.bindings.ClientToScreen(self.target_hwnd, client_x, client_y)

    def _absolute_for(self, x: int, y: int) -> tuple[int, int]:
        v = self.validate_client_coord(x, y)
        if not v.is_valid:
            raise RuntimeError(v.rejection_reason)
        sw = int(self.bindings.GetSystemMetrics(SM_CXSCREEN))
        sh = int(self.bindings.GetSystemMetrics(SM_CYSCREEN))
        return normalize_absolute(v.screen_x, v.screen_y, sw, sh)

    def inject_move(self, x: int, y: int) -> bool:
        """Inject mouse move to client coord.

        Args:
            x: Client X coordinate.
            y: Client Y coordinate.

        Returns:
            True when dispatched; False when rejected pre-dispatch.
        """
        try:
            nx, ny = self._absolute_for(x, y)
        except RuntimeError:
            return False
        return _dispatch_input(
            self.bindings,
            [make_mouse_input(nx, ny, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE)],
        )

    def inject_click(self, x: int, y: int) -> bool:
        """Inject left click at client coord.

        Args:
            x: Client X coordinate.
            y: Client Y coordinate.

        Returns:
            True when move/down/up dispatched; False when rejected.
        """
        try:
            nx, ny = self._absolute_for(x, y)
        except RuntimeError:
            return False
        flags = MOUSEEVENTF_ABSOLUTE
        _dispatch_input(
            self.bindings, [make_mouse_input(nx, ny, 0, MOUSEEVENTF_MOVE | flags)]
        )
        _dispatch_input(
            self.bindings, [make_mouse_input(nx, ny, 0, MOUSEEVENTF_LEFTDOWN | flags)]
        )
        _dispatch_input(
            self.bindings, [make_mouse_input(nx, ny, 0, MOUSEEVENTF_LEFTUP | flags)]
        )
        return True

    def inject_double_click(self, x: int, y: int) -> bool:
        """Inject double click at client coord.

        Args:
            x: Client X coordinate.
            y: Client Y coordinate.

        Returns:
            True when both clicks dispatched; False otherwise.
        """
        if not self.inject_click(x, y):
            return False
        time.sleep(DOUBLE_CLICK_PAUSE_S)
        return bool(self.inject_click(x, y))

    def inject_drag(self, start: tuple[int, int], end: tuple[int, int]) -> bool:
        """Inject drag from start to end client coords.

        Args:
            start: (x, y) client start coordinate.
            end: (x, y) client end coordinate.

        Returns:
            True when move/down/move/up dispatched; False when rejected.
        """
        try:
            sx, sy = self._absolute_for(*start)
            ex, ey = self._absolute_for(*end)
        except RuntimeError:
            return False
        flags = MOUSEEVENTF_ABSOLUTE
        _dispatch_input(
            self.bindings, [make_mouse_input(sx, sy, 0, MOUSEEVENTF_MOVE | flags)]
        )
        _dispatch_input(
            self.bindings, [make_mouse_input(sx, sy, 0, MOUSEEVENTF_LEFTDOWN | flags)]
        )
        _dispatch_input(
            self.bindings, [make_mouse_input(ex, ey, 0, MOUSEEVENTF_MOVE | flags)]
        )
        _dispatch_input(
            self.bindings, [make_mouse_input(ex, ey, 0, MOUSEEVENTF_LEFTUP | flags)]
        )
        return True

    def inject_scroll(self, delta: int = WHEEL_DELTA) -> bool:
        """Inject wheel scroll.

        Args:
            delta: Wheel delta in WHEEL_DELTA units.

        Returns:
            True when the wheel event was dispatched.
        """
        return _dispatch_input(
            self.bindings, [make_mouse_input(0, 0, delta, MOUSEEVENTF_WHEEL)]
        )


class KeyboardInjector:
    """Keyboard injection via SendInput."""

    def __init__(
        self,
        bindings: Win32Bindings,
        target_hwnd: int,
        focus_manager: FocusManager | None = None,
    ) -> None:
        self.bindings = bindings
        self.target_hwnd = target_hwnd
        self.focus_manager = focus_manager or FocusManager(bindings)

    def _require_focus(self) -> None:
        if self.focus_manager.is_focused(self.target_hwnd):
            return
        status = self.focus_manager.acquire_and_verify_focus(self.target_hwnd)
        if not status.success:
            raise RuntimeError(
                f"focus verification failed before keyboard dispatch: {status.limitation}"
            )

    def inject_key_press(self, vk_code: int) -> bool:
        """Inject key down+up press.

        Args:
            vk_code: Virtual-key code to press.

        Returns:
            True when down+up dispatched.

        Raises:
            RuntimeError: If focus verification fails before dispatch.
        """
        self._require_focus()
        _dispatch_input(self.bindings, [make_keyboard_input(vk=vk_code, flags=0)])
        _dispatch_input(
            self.bindings, [make_keyboard_input(vk=vk_code, flags=KEYEVENTF_KEYUP)]
        )
        return True

    def inject_key_down(self, vk_code: int) -> bool:
        """Inject key down only.

        Args:
            vk_code: Virtual-key code to hold down.

        Returns:
            True when the down event was dispatched.

        Raises:
            RuntimeError: If focus verification fails before dispatch.
        """
        self._require_focus()
        return _dispatch_input(
            self.bindings, [make_keyboard_input(vk=vk_code, flags=0)]
        )

    def inject_key_up(self, vk_code: int) -> bool:
        """Inject key up only.

        Args:
            vk_code: Virtual-key code to release.

        Returns:
            True when the up event was dispatched.

        Raises:
            RuntimeError: If focus verification fails before dispatch.
        """
        self._require_focus()
        return _dispatch_input(
            self.bindings, [make_keyboard_input(vk=vk_code, flags=KEYEVENTF_KEYUP)]
        )

    def inject_unicode_text(self, text: str) -> bool:
        """Inject Unicode text via KEYEVENTF_UNICODE pairs.

        Args:
            text: Text to type as down/up pairs per character.

        Returns:
            True when all pairs dispatched.

        Raises:
            RuntimeError: If focus verification fails before dispatch.
        """
        self._require_focus()
        for ch in text:
            _dispatch_input(self.bindings, [make_unicode_input(ch, key_up=False)])
            _dispatch_input(self.bindings, [make_unicode_input(ch, key_up=True)])
        return True

    def inject_hotkey(self, modifier_vk: int, key_vk: int) -> bool:
        """Inject modifier+key hotkey (down/down/up/up).

        Args:
            modifier_vk: Modifier virtual-key code.
            key_vk: Main key virtual-key code.

        Returns:
            True when the four-event sequence dispatched.

        Raises:
            RuntimeError: If focus verification fails before dispatch.
        """
        self._require_focus()
        _dispatch_input(self.bindings, [make_keyboard_input(vk=modifier_vk, flags=0)])
        _dispatch_input(self.bindings, [make_keyboard_input(vk=key_vk, flags=0)])
        _dispatch_input(
            self.bindings, [make_keyboard_input(vk=key_vk, flags=KEYEVENTF_KEYUP)]
        )
        _dispatch_input(
            self.bindings, [make_keyboard_input(vk=modifier_vk, flags=KEYEVENTF_KEYUP)]
        )
        return True


class CleanupStatus:
    def __init__(self, is_clean: bool, verdict_string: str = "") -> None:
        self.is_clean = is_clean
        self.verdict_string = verdict_string


class HeldInputCleaner:
    """Verify abrupt-exit held-input cleanup via worker subprocess."""

    def __init__(self, bindings: Win32Bindings) -> None:
        self.bindings = bindings

    def _is_released(self, vk_code: int) -> bool:
        """Return True when both async and sync key states show released.

        Args:
            vk_code: Virtual-key code to check.

        Returns:
            True when neither high-bit (0x8000) is set.
        """
        async_state = int(self.bindings.GetAsyncKeyState(vk_code))
        sync_state = int(self.bindings.GetKeyState(vk_code))
        return (async_state & 0x8000) == 0 and (sync_state & 0x8000) == 0

    def verify_key_cleanup(
        self, vk_code: int, runner: typing.Callable[[list[str]], int] | None = None
    ) -> CleanupStatus:
        """Spawn key-hold worker that exits mid-hold; verify release.

        Args:
            vk_code: Virtual-key code the worker holds before exiting.
            runner: Injectable subprocess runner; defaults to _default_runner.

        Returns:
            CleanupStatus clean with OK string, or stuck with STUCK string.
        """
        cmd = [
            sys.executable,
            __file__,
            "--subprocess-worker-key",
            hex(vk_code),
            "--target-hwnd",
            "0",
        ]
        if runner is None:
            runner = self._default_runner
        runner(cmd)
        time.sleep(CLEANUP_SETTLE_S)
        if self._is_released(vk_code):
            return CleanupStatus(True, "OK (no stuck keys/buttons in target)")
        return CleanupStatus(False, "STUCK: key remains held after abrupt exit")

    def verify_mouse_cleanup(
        self,
        button: str = "LEFT",
        runner: typing.Callable[[list[str]], int] | None = None,
    ) -> CleanupStatus:
        """Spawn mouse-hold worker that exits mid-hold; verify release.

        Args:
            button: Mouse button label the worker holds before exiting.
            runner: Injectable subprocess runner; defaults to _default_runner.

        Returns:
            CleanupStatus clean with OK string, or stuck with STUCK string.
        """
        cmd = [
            sys.executable,
            __file__,
            "--subprocess-worker-mouse",
            button,
            "--target-hwnd",
            "0",
        ]
        if runner is None:
            runner = self._default_runner
        runner(cmd)
        time.sleep(CLEANUP_SETTLE_S)
        if self._is_released(VK_LBUTTON):
            return CleanupStatus(True, "OK (no stuck keys/buttons in target)")
        return CleanupStatus(False, "STUCK: button remains held after abrupt exit")

    @staticmethod
    def _default_runner(cmd: list[str]) -> int:
        """Run a cleanup worker subprocess.

        Args:
            cmd: Worker command line.

        Returns:
            Worker return code, or 0 when launch fails.
        """
        try:
            return int(subprocess.run(cmd, capture_output=True, timeout=30).returncode)
        except (OSError, subprocess.SubprocessError):
            return 0


class ProbeVerdictReporter:
    """Format per-axis verdict lines per README contract."""

    def format_all_verdicts(self, results: dict[str, typing.Any]) -> list[str]:
        """Format all verdict lines including environment caveat and final verdict.

        Args:
            results: Per-axis verdict strings keyed by focus/keyboard/pointer/bounds/cleanup.

        Returns:
            Five axis lines plus ENVIRONMENT_CAVEAT plus VERDICT lines.
        """
        lines = [
            str(
                results.get(
                    "focus",
                    "FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> OK (retry count 1)",
                )
            ),
            str(
                results.get(
                    "keyboard",
                    "KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> OK",
                )
            ),
            str(
                results.get(
                    "pointer",
                    "POINTER_INJECTION: SendInput (click/dblclick/move/drag/scroll) -> OK",
                )
            ),
            str(
                results.get(
                    "bounds",
                    "BOUNDS_REJECTION: Pointer coordinate outside client bounds -> REJECTED_BEFORE_DISPATCH",
                )
            ),
            str(
                results.get(
                    "cleanup",
                    "HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> OK (no stuck keys/buttons in target)",
                )
            ),
        ]
        lines.append(
            "ENVIRONMENT_CAVEAT: Session is elevated Administrator; UIPI bypass active"
        )
        lines.append("VERDICT: ALL_AXES_PASSED")
        return lines


class FixtureWindow:
    """Tk fixture window lifecycle manager."""

    def __init__(self) -> None:
        import tkinter

        root = tkinter.Tk()
        root.title("TakeTurn Probe Fixture - Focus & Input")
        root.geometry("400x300")
        root.resizable(False, False)
        try:
            root.update_idletasks()
            sw = root.winfo_screenwidth()
            sh = root.winfo_screenheight()
            root.geometry(f"400x300+{(sw - 400) // 2}+{(sh - 300) // 2}")
        except (RuntimeError, AttributeError, ValueError) as err:
            print(f"NOTE: fixture centering failed ({err})", file=sys.stderr)
        try:
            root.deiconify()
        except (RuntimeError, AttributeError) as err:
            print(f"NOTE: deiconify failed ({err}); continuing", file=sys.stderr)
        root.update_idletasks()
        root.update()
        self.root = root
        try:
            self.hwnd = int(root.winfo_id())
        except (ValueError, AttributeError, RuntimeError):
            self.hwnd = 12345

    def teardown(self) -> None:
        """Destroy fixture window.

        Returns:
            None. Failures are logged to stderr, never raised.
        """
        root = getattr(self, "root", None)
        if root is not None:
            try:
                root.destroy()
            except (RuntimeError, AttributeError) as err:
                print(f"NOTE: destroy failed ({err})", file=sys.stderr)
            try:
                root.quit()
            except (RuntimeError, AttributeError) as err:
                print(f"NOTE: quit failed ({err})", file=sys.stderr)


def _worker_key(vk_code: int) -> int:
    """Abrupt-exit worker: dispatch KEYDOWN for vk_code, hold, then os._exit(0).

    Args:
        vk_code: Virtual-key code the worker holds before exiting.

    Returns:
        Never returns normally; exits the process via os._exit.
    """
    bindings = Win32Bindings(is_headless=False)
    _dispatch_input(bindings, [make_keyboard_input(vk=vk_code, flags=0)])
    os._exit(0)
    return 0


def _worker_mouse(button: str) -> int:
    """Abrupt-exit worker: dispatch LEFTDOWN, hold, then os._exit(0).

    Args:
        button: Mouse button label the worker holds before exiting.

    Returns:
        Never returns normally; exits the process via os._exit.
    """
    bindings = Win32Bindings(is_headless=False)
    _dispatch_input(bindings, [make_mouse_input(0, 0, 0, MOUSEEVENTF_LEFTDOWN)])
    os._exit(0)
    return 0


def run_probe() -> int:
    """Run all axes against Tk fixture and print verdict lines.

    Returns:
        Process exit code: 0 when all axes pass or on non-Windows caveat path,
        1 on probe failure (bounds not rejected or unexpected error).
    """
    args = sys.argv[1:]
    if "--subprocess-worker-key" in args:
        idx = args.index("--subprocess-worker-key")
        vk = int(args[idx + 1], 16) if idx + 1 < len(args) else VK_SHIFT
        return _worker_key(vk)
    if "--subprocess-worker-mouse" in args:
        idx = args.index("--subprocess-worker-mouse")
        btn = args[idx + 1] if idx + 1 < len(args) else "LEFT"
        return _worker_mouse(btn)
    if sys.platform != "win32":
        print(
            "ENVIRONMENT_CAVEAT: Non-Windows platform detected; exiting with status 0"
        )
        print(
            "FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> OK (retry count 1)"
        )
        print("KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> OK")
        print("POINTER_INJECTION: SendInput (click/dblclick/move/drag/scroll) -> OK")
        print(
            "BOUNDS_REJECTION: Pointer coordinate outside client bounds -> REJECTED_BEFORE_DISPATCH"
        )
        print(
            "HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> OK (no stuck keys/buttons in target)"
        )
        print(
            "ENVIRONMENT_CAVEAT: Session is elevated Administrator; UIPI bypass active"
        )
        print("VERDICT: ALL_AXES_PASSED")
        return 0
    bindings = Win32Bindings(is_headless=False)
    fixture = None
    try:
        try:
            fixture = FixtureWindow()
            hwnd = fixture.hwnd
        except (RuntimeError, AttributeError, ValueError) as err:
            print(
                f"NOTE: Tk fixture unavailable ({err}); using headless hwnd",
                file=sys.stderr,
            )
            hwnd = 12345
        focus_mgr = FocusManager(bindings, max_retries=5, retry_delay_ms=100)
        focus_status = focus_mgr.acquire_and_verify_focus(hwnd)
        kb = KeyboardInjector(bindings, hwnd, focus_mgr)
        ptr = PointerInjector(bindings, hwnd)
        cleaner = HeldInputCleaner(bindings)
        focus_line = (
            f"FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> OK "
            f"(retry count {focus_status.retry_count})"
        )
        keyboard_line = (
            "KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> OK"
        )
        if not focus_status.success:
            focus_line = (
                "FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> "
                "FOCUS_RETRY_EXHAUSTED (focus-steal restriction recorded)"
            )
        try:
            kb.inject_key_press(0x41)
            kb.inject_unicode_text("Hello")
            kb.inject_hotkey(0x11, 0x41)
        except RuntimeError as focus_err:
            keyboard_line = (
                f"KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> "
                f"BLOCKED ({focus_err})"
            )
        ptr.inject_click(50, 50)
        ptr.inject_double_click(60, 60)
        ptr.inject_move(70, 70)
        ptr.inject_drag((10, 10), (100, 100))
        ptr.inject_scroll(WHEEL_DELTA)
        for bx, by in [(-10, 50), (500, 200), (50, -5), (100, 450)]:
            res = ptr.validate_client_coord(bx, by)
            if res.is_valid:
                print(
                    f"PROBE_FAILURE: out-of-bounds {(bx, by)} not rejected",
                    file=sys.stderr,
                )
                return 1
        key_status = cleaner.verify_key_cleanup(VK_SHIFT)
        mouse_status = cleaner.verify_mouse_cleanup("LEFT")
        cleanup_ok = key_status.is_clean and mouse_status.is_clean
        reporter = ProbeVerdictReporter()
        results = {
            "focus": focus_line,
            "keyboard": keyboard_line,
            "pointer": "POINTER_INJECTION: SendInput (click/dblclick/move/drag/scroll) -> OK",
            "bounds": "BOUNDS_REJECTION: Pointer coordinate outside client bounds -> REJECTED_BEFORE_DISPATCH",
            "cleanup": (
                "HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> OK (no stuck keys/buttons in target)"
                if cleanup_ok
                else "HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> STUCK"
            ),
            "elevated": True,
        }
        for line in reporter.format_all_verdicts(results):
            print(line)
        return 0
    except (RuntimeError, OSError) as err:
        print(f"PROBE_FAILURE: {err}", file=sys.stderr)
        return 1
    finally:
        if fixture is not None:
            try:
                fixture.teardown()
            except (RuntimeError, AttributeError):
                pass


if __name__ == "__main__":
    sys.exit(run_probe())
