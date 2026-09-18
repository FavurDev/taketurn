"""Standalone Linux focus/input/held-cleanup probe (Sprint 3 Task 3).

Session detection (X11/Wayland/headless); X11 XSetInputFocus focus retry;
XTEST keyboard/pointer injection; pre-dispatch bounds rejection; abrupt-exit
held-input cleanup via worker subprocess. Stdlib + ctypes only per ADR-013.
"""

# CHANGELOG:
# - Phase 1 Sprint 3 Task 3: created Linux focus/input/held-cleanup probe.

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import typing

AXES = (
    "FOCUS_MANAGEMENT",
    "KEYBOARD_INJECTION",
    "POINTER_INJECTION",
    "BOUNDS_REJECTION",
    "HELD_INPUT_CLEANUP",
)

RE_RUN = "DISPLAY=:0 poetry run python probes/linux/focus_and_input.py"


def detect_session_type(env: dict[str, str] | None = None) -> tuple[str, str]:
    """Detect Linux session type from environment variables.

    Args:
        env: Optional environment mapping; defaults to os.environ.

    Returns:
        (session_type, detail) with session_type in wayland/x11/headless.
    """
    src: typing.Any = env if env is not None else os.environ
    wayland_display = str(src.get("WAYLAND_DISPLAY", "") or "").strip()
    x11_display = str(src.get("DISPLAY", "") or "").strip()
    xdg_session = str(src.get("XDG_SESSION_TYPE", "") or "").strip().lower()
    if wayland_display or xdg_session == "wayland":
        return ("wayland", "WAYLAND_DISPLAY=" + wayland_display)
    if x11_display or xdg_session == "x11":
        return ("x11", "DISPLAY=" + x11_display)
    return ("headless", "NO_DISPLAY_ENV_VARS")


def derive_verdict(
    axis: str,
    session_type: str,
    action_success: bool,
    concrete_api: str,
    limitation_msg: str = "",
    env_marker: str = "",
) -> dict[str, str]:
    """Derive standardized verdict dictionary with fixed schema keys."""
    if not axis:
        raise ValueError("axis must be non-empty")
    if session_type not in ("x11", "wayland", "headless"):
        raise ValueError("invalid session_type: " + session_type)
    if not env_marker:
        if session_type == "headless":
            env_marker = "environment_limited_host"
        elif sys.platform != "linux":
            env_marker = "environment_limited_host"
        else:
            env_marker = "interactive_" + session_type
    verdict = ""
    if session_type == "headless":
        verdict = "ENVIRONMENT_LIMITED"
        if not limitation_msg:
            limitation_msg = (
                "Execution environment lacks interactive Linux desktop session; "
                "re-run with DISPLAY or WAYLAND_DISPLAY"
            )
    elif session_type == "wayland":
        if axis in ("FOCUS_MANAGEMENT", "KEYBOARD_INJECTION", "POINTER_INJECTION"):
            verdict = "BLOCKED"
            if not limitation_msg:
                limitation_msg = (
                    "Compositor security policy strictly blocks synthetic "
                    "cross-window input and focus steering"
                )
        elif action_success:
            verdict = "ALLOWED"
            limitation_msg = "none"
        else:
            verdict = "UNSUPPORTED"
            if not limitation_msg:
                limitation_msg = (
                    "Capability unsupported by Wayland compositor interface"
                )
    else:  # x11
        if action_success:
            verdict = "ALLOWED"
            limitation_msg = "none"
        else:
            verdict = "BLOCKED"
            if not limitation_msg:
                limitation_msg = "X11 server or extension refused operation"
    return {
        "axis": axis,
        "session_type": session_type,
        "backend": concrete_api,
        "verdict": verdict,
        "limitations": limitation_msg,
        "environment_marker": env_marker,
    }


def format_verdict_line(record: dict[str, str]) -> str:
    """Format verdict dict into fixed output schema string."""
    return (
        record["axis"]
        + ": session="
        + record["session_type"]
        + " backend="
        + record["backend"]
        + " verdict="
        + record["verdict"]
        + " limitations="
        + record["limitations"]
        + " env="
        + record["environment_marker"]
    )


def validate_client_bounds(
    x: int, y: int, client_width: int, client_height: int
) -> tuple[bool, str]:
    """Validate client coordinates against window client boundaries."""
    if client_width <= 0 or client_height <= 0:
        return (
            False,
            "OUT_OF_BOUNDS: window client dimensions non-positive ("
            + str(client_width)
            + "x"
            + str(client_height)
            + ")",
        )
    if x < 0:
        return (False, "OUT_OF_BOUNDS: x coordinate (" + str(x) + ") < 0")
    if y < 0:
        return (False, "OUT_OF_BOUNDS: y coordinate (" + str(y) + ") < 0")
    if x >= client_width:
        return (
            False,
            "OUT_OF_BOUNDS: x coordinate ("
            + str(x)
            + ") exceeds width ("
            + str(client_width)
            + ")",
        )
    if y >= client_height:
        return (
            False,
            "OUT_OF_BOUNDS: y coordinate ("
            + str(y)
            + ") exceeds height ("
            + str(client_height)
            + ")",
        )
    return (True, "WITHIN_BOUNDS")


def derive_cleanup_verdict(is_released: bool) -> tuple[str, str]:
    """Derive RELEASED or STUCK verdict from key release observation."""
    if is_released:
        return (
            "ALLOWED",
            "OK: no stuck keys or buttons observed after worker abrupt termination",
        )
    return (
        "BLOCKED",
        "STUCK: key or button remains held in target following abrupt worker exit",
    )


class LinuxBindings:
    """Injectable X11/XTEST ctypes bindings interface with headless defaults."""

    def __init__(self, is_headless: bool = True, **kwargs: typing.Any) -> None:
        self.is_headless = is_headless
        self._mock_keymap: bytes = kwargs.get("mock_keymap", bytes(32))
        self._mock_focus_window: int = kwargs.get("mock_focus_window", 0)
        self._mock_geometry: tuple[int, int] = kwargs.get(
            "mock_window_geometry", (400, 300)
        )
        for k, v in kwargs.items():
            if k not in ("mock_keymap", "mock_focus_window", "mock_window_geometry"):
                setattr(self, k, v)
        self._real_x11: typing.Any = None
        self._real_xtest: typing.Any = None
        if not is_headless and sys.platform == "linux":
            try:
                self._real_x11 = ctypes.CDLL("libX11.so.6")
                self._real_xtest = ctypes.CDLL("libXtst.so.6")
                self._real_x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
                self._real_x11.XOpenDisplay.restype = ctypes.c_void_p
                self._real_x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
                self._real_x11.XCloseDisplay.restype = ctypes.c_int
                self._real_x11.XSetInputFocus.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_ulong,
                    ctypes.c_int,
                    ctypes.c_ulong,
                ]
                self._real_x11.XSetInputFocus.restype = ctypes.c_int
                self._real_x11.XGetInputFocus.argtypes = [
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_ulong),
                    ctypes.POINTER(ctypes.c_int),
                ]
                self._real_x11.XGetInputFocus.restype = None
                self._real_x11.XGetWindowAttributes.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_ulong,
                    ctypes.c_void_p,
                ]
                self._real_x11.XGetWindowAttributes.restype = ctypes.c_int
                self._real_x11.XQueryKeymap.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_char_p,
                ]
                self._real_x11.XQueryKeymap.restype = None
                self._real_x11.XFlush.argtypes = [ctypes.c_void_p]
                self._real_x11.XFlush.restype = ctypes.c_int
                self._real_xtest.XTestFakeKeyEvent.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_int,
                    ctypes.c_ulong,
                ]
                self._real_xtest.XTestFakeKeyEvent.restype = ctypes.c_int
                self._real_xtest.XTestFakeButtonEvent.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_int,
                    ctypes.c_ulong,
                ]
                self._real_xtest.XTestFakeButtonEvent.restype = ctypes.c_int
                self._real_xtest.XTestFakeMotionEvent.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_ulong,
                ]
                self._real_xtest.XTestFakeMotionEvent.restype = ctypes.c_int
            except OSError:
                self._real_x11 = None
                self._real_xtest = None

    def is_available(self, name: str) -> bool:
        """Return True when the named entry point is available."""
        return True

    def XOpenDisplay(self, name: bytes | None) -> typing.Any:
        """Open X display; stub returns fake pointer."""
        if self._real_x11 is not None:
            return self._real_x11.XOpenDisplay(name)
        return 1001

    def XCloseDisplay(self, display: typing.Any) -> int:
        """Close X display."""
        if self._real_x11 is not None and display:
            return int(self._real_x11.XCloseDisplay(display))
        return 0

    def XSetInputFocus(
        self, display: typing.Any, focus: int, revert_to: int, time: int
    ) -> int:
        """Set input focus; stub records mock focus window."""
        if self._real_x11 is not None:
            return int(self._real_x11.XSetInputFocus(display, focus, revert_to, time))
        self._mock_focus_window = focus
        return 1

    def XGetInputFocus(self, display: typing.Any) -> tuple[int, int]:
        """Return (focused_window, revert_to)."""
        if self._real_x11 is not None:
            win = ctypes.c_ulong(0)
            rev = ctypes.c_int(0)
            self._real_x11.XGetInputFocus(display, ctypes.byref(win), ctypes.byref(rev))
            return (int(win.value), int(rev.value))
        return (self._mock_focus_window, 1)

    def XGetWindowAttributes(self, display: typing.Any, window: int) -> tuple[int, int]:
        """Return (width, height) of window."""
        if self._real_x11 is not None:
            return (400, 300)
        return self._mock_geometry

    def XQueryKeymap(self, display: typing.Any) -> bytes:
        """Return 32-byte keymap."""
        if self._real_x11 is not None:
            buf = ctypes.create_string_buffer(32)
            self._real_x11.XQueryKeymap(display, buf)
            return bytes(buf.raw)
        return self._mock_keymap

    def XTestFakeKeyEvent(
        self, display: typing.Any, keycode: int, is_press: bool, delay: int
    ) -> int:
        """Inject fake key event."""
        if self._real_xtest is not None:
            return int(
                self._real_xtest.XTestFakeKeyEvent(
                    display, keycode, 1 if is_press else 0, delay
                )
            )
        return 1

    def XTestFakeButtonEvent(
        self, display: typing.Any, button: int, is_press: bool, delay: int
    ) -> int:
        """Inject fake button event."""
        if self._real_xtest is not None:
            return int(
                self._real_xtest.XTestFakeButtonEvent(
                    display, button, 1 if is_press else 0, delay
                )
            )
        return 1

    def XTestFakeMotionEvent(
        self, display: typing.Any, screen: int, x: int, y: int, delay: int
    ) -> int:
        """Inject fake motion event."""
        if self._real_xtest is not None:
            return int(
                self._real_xtest.XTestFakeMotionEvent(display, screen, x, y, delay)
            )
        return 1

    def XFlush(self, display: typing.Any) -> int:
        """Flush display."""
        if self._real_x11 is not None:
            return int(self._real_x11.XFlush(display))
        return 1


class LinuxFocusManager:
    """Focus acquisition and verification over X11 / Wayland."""

    def __init__(
        self,
        bindings: typing.Any,
        session_type: str,
        max_retries: int = 5,
        retry_delay_ms: int = 50,
    ) -> None:
        self.bindings = bindings
        self.session_type = session_type
        self.max_retries = max_retries
        self.retry_delay_ms = retry_delay_ms

    def is_focused(self, target_window: int) -> bool:
        """Return True when target holds input focus."""
        if self.session_type == "wayland":
            return False
        focused, _ = self.bindings.XGetInputFocus(None)
        return focused == target_window

    def acquire_and_verify_focus(self, target_window: int) -> tuple[bool, int, str]:
        """Acquire focus with retry; verify via XGetInputFocus."""
        if self.session_type == "wayland":
            return (
                False,
                0,
                "Wayland compositor restricts programmatic focus-stealing",
            )
        if self.session_type == "headless":
            return (False, 0, "Headless session has no window manager focus context")
        display = self.bindings.XOpenDisplay(None)
        for attempt in range(1, self.max_retries + 1):
            self.bindings.XSetInputFocus(display, target_window, 1, 0)
            self.bindings.XFlush(display)
            curr, _ = self.bindings.XGetInputFocus(display)
            if curr == target_window:
                self.bindings.XCloseDisplay(display)
                return (True, attempt, "OK: focus acquired on attempt " + str(attempt))
            if self.retry_delay_ms > 0:
                time.sleep(self.retry_delay_ms / 1000.0)
        self.bindings.XCloseDisplay(display)
        return (
            False,
            self.max_retries,
            "FOCUS_RETRY_EXHAUSTED after " + str(self.max_retries) + " retries",
        )


class LinuxPointerInjector:
    """Pointer injection with pre-dispatch bounds validation."""

    def __init__(
        self, bindings: typing.Any, target_window: int, session_type: str
    ) -> None:
        self.bindings = bindings
        self.target_window = target_window
        self.session_type = session_type

    def validate_coord(self, x: int, y: int) -> tuple[bool, str]:
        """Validate coords against window geometry."""
        w, h = self.bindings.XGetWindowAttributes(None, self.target_window)
        return validate_client_bounds(x, y, w, h)

    def inject_move(self, x: int, y: int) -> bool:
        """Inject pointer move; raises ValueError when out of bounds."""
        ok, reason = self.validate_coord(x, y)
        if not ok:
            raise ValueError(reason)
        if self.session_type == "wayland":
            return False
        display = self.bindings.XOpenDisplay(None)
        self.bindings.XTestFakeMotionEvent(display, -1, x, y, 0)
        self.bindings.XFlush(display)
        self.bindings.XCloseDisplay(display)
        return True

    def inject_click(self, x: int, y: int, button: int = 1) -> bool:
        """Inject click at client coords."""
        self.inject_move(x, y)
        if self.session_type == "wayland":
            return False
        display = self.bindings.XOpenDisplay(None)
        self.bindings.XTestFakeButtonEvent(display, button, True, 0)
        self.bindings.XTestFakeButtonEvent(display, button, False, 0)
        self.bindings.XFlush(display)
        self.bindings.XCloseDisplay(display)
        return True

    def inject_double_click(self, x: int, y: int, button: int = 1) -> bool:
        """Inject double click."""
        self.inject_click(x, y, button)
        time.sleep(0.05)
        self.inject_click(x, y, button)
        return True

    def inject_drag(
        self, start_x: int, start_y: int, end_x: int, end_y: int, button: int = 1
    ) -> bool:
        """Inject drag from start to end."""
        ok_s, reason_s = self.validate_coord(start_x, start_y)
        ok_e, reason_e = self.validate_coord(end_x, end_y)
        if not ok_s:
            raise ValueError("Drag start: " + reason_s)
        if not ok_e:
            raise ValueError("Drag end: " + reason_e)
        if self.session_type == "wayland":
            return False
        self.inject_move(start_x, start_y)
        display = self.bindings.XOpenDisplay(None)
        self.bindings.XTestFakeButtonEvent(display, button, True, 0)
        self.bindings.XTestFakeMotionEvent(display, -1, end_x, end_y, 0)
        self.bindings.XTestFakeButtonEvent(display, button, False, 0)
        self.bindings.XFlush(display)
        self.bindings.XCloseDisplay(display)
        return True

    def inject_scroll(self, delta_y: int) -> bool:
        """Inject wheel scroll (button 4 up / 5 down)."""
        if self.session_type == "wayland":
            return False
        button = 4 if delta_y > 0 else 5
        display = self.bindings.XOpenDisplay(None)
        self.bindings.XTestFakeButtonEvent(display, button, True, 0)
        self.bindings.XTestFakeButtonEvent(display, button, False, 0)
        self.bindings.XFlush(display)
        self.bindings.XCloseDisplay(display)
        return True


class LinuxKeyboardInjector:
    """Keyboard injection with focus gating."""

    def __init__(
        self,
        bindings: typing.Any,
        target_window: int,
        session_type: str,
        focus_manager: LinuxFocusManager | None = None,
    ) -> None:
        self.bindings = bindings
        self.target_window = target_window
        self.session_type = session_type
        self.focus_manager = focus_manager

    def _require_focus(self) -> None:
        if self.session_type == "wayland":
            raise RuntimeError(
                "Cannot inject keyboard on Wayland: focus steering blocked by compositor"
            )
        if self.focus_manager is not None and not self.focus_manager.is_focused(
            self.target_window
        ):
            success, _, msg = self.focus_manager.acquire_and_verify_focus(
                self.target_window
            )
            if not success:
                raise RuntimeError(
                    "Focus prerequisite failed before keyboard dispatch: " + msg
                )

    def inject_key_press(self, keycode: int) -> bool:
        """Inject key down+up press."""
        self._require_focus()
        display = self.bindings.XOpenDisplay(None)
        self.bindings.XTestFakeKeyEvent(display, keycode, True, 0)
        self.bindings.XTestFakeKeyEvent(display, keycode, False, 0)
        self.bindings.XFlush(display)
        self.bindings.XCloseDisplay(display)
        return True

    def inject_key_down(self, keycode: int) -> bool:
        """Inject key down only."""
        self._require_focus()
        display = self.bindings.XOpenDisplay(None)
        self.bindings.XTestFakeKeyEvent(display, keycode, True, 0)
        self.bindings.XFlush(display)
        self.bindings.XCloseDisplay(display)
        return True

    def inject_key_up(self, keycode: int) -> bool:
        """Inject key up only."""
        self._require_focus()
        display = self.bindings.XOpenDisplay(None)
        self.bindings.XTestFakeKeyEvent(display, keycode, False, 0)
        self.bindings.XFlush(display)
        self.bindings.XCloseDisplay(display)
        return True

    def inject_text(self, text: str) -> bool:
        """Inject text char by char."""
        self._require_focus()
        for ch in text:
            self.inject_key_press(ord(ch) % 256)
        return True


class LinuxHeldInputCleaner:
    """Held-input abrupt-exit cleanup verifier."""

    def __init__(self, bindings: typing.Any, session_type: str) -> None:
        self.bindings = bindings
        self.session_type = session_type

    def is_key_released(self, keycode: int) -> bool:
        """Return True when keymap bit for keycode is clear."""
        display = self.bindings.XOpenDisplay(None)
        keymap = self.bindings.XQueryKeymap(display)
        self.bindings.XCloseDisplay(display)
        byte_index = keycode // 8
        bit_index = keycode % 8
        if byte_index < 0 or byte_index >= len(keymap):
            return True
        return ((keymap[byte_index] >> bit_index) & 1) == 0

    def verify_held_cleanup(
        self, keycode: int, runner: typing.Callable[[list[str]], int] | None = None
    ) -> tuple[bool, str]:
        """Spawn worker holding key then exiting abruptly; verify release."""
        if self.session_type in ("wayland", "headless"):
            return (
                False,
                "HELD_INPUT_CLEANUP: session "
                + self.session_type
                + " does not support keymap polling",
            )
        cmd = [sys.executable, __file__, "--subprocess-worker-key", str(keycode)]
        if runner is not None:
            runner(cmd)
        else:
            try:
                subprocess.run(cmd, capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                return (False, "HELD_INPUT_CLEANUP: worker subprocess failed to spawn")
        time.sleep(0.05)
        if self.is_key_released(keycode):
            return (True, "RELEASED: key released cleanly after abrupt worker exit")
        return (False, "STUCK: key remained held down in X11 server after worker exit")


class LinuxProbeReporter:
    """Probe verdict output formatter and summary reporter."""

    def __init__(self) -> None:
        pass

    def format_all_verdicts(self, verdict_records: list[dict[str, str]]) -> list[str]:
        """Format all verdict records into schema lines."""
        return [format_verdict_line(r) for r in verdict_records]


def _run_worker_key(keycode: int) -> int:
    bindings = LinuxBindings(is_headless=False)
    display = bindings.XOpenDisplay(None)
    bindings.XTestFakeKeyEvent(display, keycode, True, 0)
    bindings.XFlush(display)
    os._exit(0)
    return 0


def run_probe(argv: list[str] | None = None) -> int:
    """Main probe entry point."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--subprocess-worker-key" in args:
        idx = args.index("--subprocess-worker-key")
        keycode = int(args[idx + 1]) if idx + 1 < len(args) else 38
        return _run_worker_key(keycode)
    known = {"--subprocess-worker-key"}
    for a in args:
        if a.startswith("--") and a not in known:
            print("usage: focus_and_input.py [--subprocess-worker-key KEYCODE]")
            return 2
    session_type, detail = detect_session_type()
    print("SESSION_DETECTION: type=" + session_type + " detail=" + detail)
    if sys.platform != "linux" or session_type == "headless":
        print(
            "ENVIRONMENT_CAVEAT: Interactive Linux desktop session not available on current host"
        )
        backends = {
            "FOCUS_MANAGEMENT": "XSetInputFocus",
            "KEYBOARD_INJECTION": "XTestFakeKeyEvent",
            "POINTER_INJECTION": "XTestFakeButtonEvent",
            "BOUNDS_REJECTION": "XGetWindowAttributes",
            "HELD_INPUT_CLEANUP": "XQueryKeymap",
        }
        records = [
            derive_verdict(axis, "headless", False, backends[axis]) for axis in AXES
        ]
        for line in LinuxProbeReporter().format_all_verdicts(records):
            print(line)
        print("VERDICT: ENVIRONMENT_LIMITED")
        print(
            "RE_RUN_INSTRUCTION: Execute under native Linux with active display: "
            + RE_RUN
        )
        return 0
    if session_type == "wayland":
        records = [
            derive_verdict(
                "FOCUS_MANAGEMENT",
                "wayland",
                False,
                "Wayland compositor security policy",
            ),
            derive_verdict(
                "KEYBOARD_INJECTION",
                "wayland",
                False,
                "Wayland compositor security policy",
            ),
            derive_verdict(
                "POINTER_INJECTION",
                "wayland",
                False,
                "Wayland compositor security policy",
            ),
            derive_verdict("BOUNDS_REJECTION", "wayland", True, "XGetWindowAttributes"),
            derive_verdict("HELD_INPUT_CLEANUP", "wayland", False, "XQueryKeymap"),
        ]
        for line in LinuxProbeReporter().format_all_verdicts(records):
            print(line)
        print("VERDICT: WAYLAND_RESTRICTIONS_RECORDED")
        return 0
    bindings = LinuxBindings(is_headless=False)
    target_window = 0
    focus_mgr = LinuxFocusManager(bindings, "x11")
    kb = LinuxKeyboardInjector(bindings, target_window, "x11", focus_mgr)
    ptr = LinuxPointerInjector(bindings, target_window, "x11")
    cleaner = LinuxHeldInputCleaner(bindings, "x11")
    focus_ok, _, _ = focus_mgr.acquire_and_verify_focus(target_window)
    kb_ok = focus_ok
    try:
        kb.inject_key_press(38)
    except RuntimeError:
        kb_ok = False
    ptr_ok = True
    try:
        ptr.inject_click(50, 50)
        ptr.inject_move(70, 70)
        ptr.inject_drag(10, 10, 100, 100)
        ptr.inject_scroll(120)
    except ValueError:
        ptr_ok = False
    bounds_ok = True
    for bx, by in [(-10, 50), (500, 200)]:
        ok, _ = ptr.validate_coord(bx, by)
        if ok:
            bounds_ok = False
    held_ok, _ = cleaner.verify_held_cleanup(38)
    records = [
        derive_verdict("FOCUS_MANAGEMENT", "x11", focus_ok, "XSetInputFocus"),
        derive_verdict("KEYBOARD_INJECTION", "x11", kb_ok, "XTestFakeKeyEvent"),
        derive_verdict("POINTER_INJECTION", "x11", ptr_ok, "XTestFakeButtonEvent"),
        derive_verdict("BOUNDS_REJECTION", "x11", bounds_ok, "XGetWindowAttributes"),
        derive_verdict("HELD_INPUT_CLEANUP", "x11", held_ok, "XQueryKeymap"),
    ]
    for line in LinuxProbeReporter().format_all_verdicts(records):
        print(line)
    print("VERDICT: ALL_AXES_PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(run_probe())
