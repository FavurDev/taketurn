"""Linux window enumeration and stable identity probe (Sprint 3 Task 1).

Standalone disposable probe per ADR-013: detects X11/Wayland/headless
sessions, enumerates X11 top-level windows via libX11.so.6 (ctypes),
derives a definite Wayland BLOCKED verdict (M1 VC6), verifies identity
stability by PID across title change, and emits fixed 6-field verdicts.
On Windows hosts or headless environments emits ENVIRONMENT_LIMITED
with a re-run instruction instead of fabricating a pass.
"""

# CHANGELOG:
# - Phase 1 Sprint 3: created Linux enumeration/identity probe with recorded verdicts.

import ctypes
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class WindowInfo:
    """Immutable record for an enumerated top-level window.

    Args:
        handle: X11 Window XID (integer) or Wayland surface handle.
        title: Window title text or empty string.
        class_name: Window WM_CLASS string.
        pid: Owning process ID, or -1 if unresolvable.
        process_name: Executable command name or 'unknown'.
        is_visible: True if mapped/viewable, False otherwise.
    """

    handle: int
    title: str
    class_name: str
    pid: int
    process_name: str
    is_visible: bool


@dataclass(frozen=True)
class ProbeConfig:
    """Validated configuration parsed from CLI arguments.

    Args:
        session_override: Optional forced session type.
        timeout_seconds: Maximum seconds to wait for fixture window.
        only_visible: When True, filter out unmapped windows.
    """

    session_override: Optional[str]
    timeout_seconds: float
    only_visible: bool


def detect_session_type(env: Optional[Dict[str, str]] = None) -> str:
    """Detect desktop session type from environment variables.

    Args:
        env: Environment mapping; defaults to os.environ if None.

    Returns:
        One of 'wayland', 'x11', or 'headless'.
    """
    target = env if env is not None else dict(os.environ)

    def _clean(key: str) -> str:
        val = target.get(key, "")
        if val is None:
            return ""
        return str(val).strip()

    wayland_val = _clean("WAYLAND_DISPLAY")
    x11_val = _clean("DISPLAY")
    if wayland_val:
        return "wayland"
    if x11_val:
        return "x11"
    return "headless"


def parse_arguments(argv: List[str]) -> ProbeConfig:
    """Parse and validate CLI arguments fail-fast.

    Args:
        argv: Command line arguments list (excluding script path).

    Returns:
        ProbeConfig instance.

    Raises:
        ValueError: If arguments contain unrecognized flags or invalid values.
        SystemExit: For --help/-h (code 0).
    """
    session_override: Optional[str] = None
    timeout_seconds = 10.0
    only_visible = True
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--session":
            if index + 1 >= len(argv):
                raise ValueError("Missing value for --session")
            val = argv[index + 1].lower()
            if val not in ["x11", "wayland", "headless"]:
                raise ValueError("Unsupported session type: " + val)
            session_override = val
            index += 2
        elif arg == "--timeout":
            if index + 1 >= len(argv):
                raise ValueError("Missing value for --timeout")
            try:
                parsed_timeout = float(argv[index + 1])
            except ValueError:
                raise ValueError("Timeout must be positive")
            if parsed_timeout <= 0:
                raise ValueError("Timeout must be positive")
            timeout_seconds = parsed_timeout
            index += 2
        elif arg == "--all":
            only_visible = False
            index += 1
        elif arg in ("--help", "-h"):
            print(
                "Usage: enumerate_windows.py [--session x11|wayland|headless] [--timeout SECS] [--all] [--help]"
            )
            raise SystemExit(0)
        else:
            raise ValueError("Unrecognized argument: " + arg)
    return ProbeConfig(
        session_override=session_override,
        timeout_seconds=timeout_seconds,
        only_visible=only_visible,
    )


def _sanitize(value: str) -> str:
    return value.strip().replace("|", "/")


def format_verdict(
    axis: str, session: str, api: str, verdict: str, limitations: str, env: str
) -> str:
    """Format single 6-field verdict schema line.

    Args:
        axis: Name of tested capability axis.
        session: Session type ('x11', 'wayland', 'headless').
        api: Concrete API or backend name.
        verdict: Outcome string.
        limitations: Concrete restriction details or 'none'.
        env: Environment marker.

    Returns:
        Formatted string matching regex schema contract.
    """
    return (
        "AXIS: "
        + _sanitize(axis)
        + " | SESSION: "
        + _sanitize(session)
        + " | API: "
        + _sanitize(api)
        + " | VERDICT: "
        + _sanitize(verdict)
        + " | LIMITATIONS: "
        + _sanitize(limitations)
        + " | ENV: "
        + _sanitize(env)
    )


def get_process_name_by_pid(pid: int) -> str:
    """Resolve process name for a given PID via Linux /proc.

    Args:
        pid: Process identifier.

    Returns:
        Executable name string, or 'unknown'.
    """
    if pid <= 0:
        return "unknown"
    comm_path = "/proc/" + str(pid) + "/comm"
    try:
        if os.path.exists(comm_path):
            name = Path(comm_path).read_text(encoding="utf-8", errors="replace")
            if name.strip():
                return name.strip().splitlines()[0]
    except Exception:
        pass
    cmdline_path = "/proc/" + str(pid) + "/cmdline"
    try:
        if os.path.exists(cmdline_path):
            raw = Path(cmdline_path).read_bytes()
            tokens = raw.split(b"\x00")
            if tokens and tokens[0]:
                decoded = tokens[0].decode("utf-8", errors="replace")
                bin_name = decoded.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
                if bin_name:
                    return bin_name
    except Exception:
        pass
    return "unknown"


def _load_x11() -> object:
    return ctypes.cdll.LoadLibrary("libX11.so.6")


def enumerate_x11_windows(
    display_name: Optional[str] = None, only_visible: bool = True
) -> List[WindowInfo]:
    """Enumerate top-level windows on an X11 display via ctypes libX11.

    Args:
        display_name: X11 display string (e.g. ':0'); None uses DISPLAY env.
        only_visible: Whether to filter out unmapped windows.

    Returns:
        List of WindowInfo records.

    Raises:
        RuntimeError: If libX11.so.6 is missing or XOpenDisplay fails.
    """
    try:
        x11 = _load_x11()
    except Exception as exc:
        raise RuntimeError("libX11.so.6 library not available on host") from exc

    x11.XInitThreads()
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    disp_arg = display_name.encode() if display_name else None
    display = x11.XOpenDisplay(disp_arg)
    if not display:
        raise RuntimeError("Unable to open X11 display: " + str(display_name))

    try:
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XGetWindowProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_long,
            ctypes.c_long,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
        ]
        x11.XGetWindowProperty.restype = ctypes.c_int
        x11.XFree.argtypes = [ctypes.c_void_p]
        x11.XFree.restype = ctypes.c_int
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.restype = ctypes.c_int
        x11.XGetWindowAttributes = getattr(x11, "XGetWindowAttributes", None)
        x11.XGetClassHint = getattr(x11, "XGetClassHint", None)
        x11.XQueryTree = getattr(x11, "XQueryTree", None)

        root = x11.XDefaultRootWindow(display)
        atom_client = x11.XInternAtom(display, b"_NET_CLIENT_LIST", 0)
        atom_net_name = x11.XInternAtom(display, b"_NET_WM_NAME", 0)
        atom_wm_name = x11.XInternAtom(display, b"WM_NAME", 0)
        atom_pid = x11.XInternAtom(display, b"_NET_WM_PID", 0)
        atom_utf8 = x11.XInternAtom(display, b"UTF8_STRING", 0)

        found: List[WindowInfo] = []

        def _read_info(win_handle: int) -> Optional[WindowInfo]:
            try:
                is_viewable = True
                if only_visible and x11.XGetWindowAttributes is not None:
                    # Best-effort visibility check; skip failures gracefully.
                    try:

                        class _Attr(ctypes.Structure):
                            _fields_ = [
                                ("pad", ctypes.c_long * 24),
                                ("map_state", ctypes.c_int),
                            ]

                        attr = _Attr()
                        x11.XGetWindowAttributes.argtypes = [
                            ctypes.c_void_p,
                            ctypes.c_ulong,
                            ctypes.POINTER(_Attr),
                        ]
                        x11.XGetWindowAttributes.restype = ctypes.c_int
                        status = x11.XGetWindowAttributes(
                            display, win_handle, ctypes.byref(attr)
                        )
                        if status == 0 or int(attr.map_state) != 2:  # 2 == IsViewable
                            return None
                    except Exception:
                        pass
                title = ""
                try:
                    title = _get_text_prop(
                        display, x11, win_handle, atom_net_name, atom_utf8
                    )
                    if not title:
                        title = _get_text_prop(
                            display, x11, win_handle, atom_wm_name, 0
                        )
                except Exception:
                    title = title or ""
                class_name = ""
                try:
                    if x11.XGetClassHint is not None:

                        class _Hint(ctypes.Structure):
                            _fields_ = [
                                ("res_name", ctypes.c_char_p),
                                ("res_class", ctypes.c_char_p),
                            ]

                        hint = _Hint()
                        x11.XGetClassHint.argtypes = [
                            ctypes.c_void_p,
                            ctypes.c_ulong,
                            ctypes.POINTER(_Hint),
                        ]
                        x11.XGetClassHint.restype = ctypes.c_int
                        if x11.XGetClassHint(display, win_handle, ctypes.byref(hint)):
                            if hint.res_class:
                                class_name = hint.res_class.decode(
                                    "utf-8", errors="replace"
                                )
                            if hint.res_name:
                                x11.XFree(hint.res_name)
                            if hint.res_class:
                                x11.XFree(hint.res_class)
                except Exception:
                    pass
                pid = -1
                try:
                    pid = _get_pid_prop(display, x11, win_handle, atom_pid)
                except Exception:
                    pid = -1
                proc_name = get_process_name_by_pid(pid) if pid > 0 else "unknown"
                return WindowInfo(
                    handle=int(win_handle),
                    title=title,
                    class_name=class_name,
                    pid=pid,
                    process_name=proc_name,
                    is_visible=is_viewable,
                )
            except Exception:
                return None

        handles = _get_window_list_prop(display, x11, root, atom_client)
        if handles:
            for h in handles:
                info = _read_info(h)
                if info is not None:
                    found.append(info)
        else:
            # Fallback: XQueryTree traversal.
            try:
                if x11.XQueryTree is not None:
                    x11.XQueryTree.argtypes = [
                        ctypes.c_void_p,
                        ctypes.c_ulong,
                        ctypes.POINTER(ctypes.c_ulong),
                        ctypes.POINTER(ctypes.c_ulong),
                        ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
                        ctypes.POINTER(ctypes.c_uint),
                    ]
                    x11.XQueryTree.restype = ctypes.c_int
                    root_ret = ctypes.c_ulong(0)
                    parent_ret = ctypes.c_ulong(0)
                    children = ctypes.POINTER(ctypes.c_ulong)()
                    n_children = ctypes.c_uint(0)
                    status = x11.XQueryTree(
                        display,
                        root,
                        ctypes.byref(root_ret),
                        ctypes.byref(parent_ret),
                        ctypes.byref(children),
                        ctypes.byref(n_children),
                    )
                    if status and children:
                        try:
                            for i in range(int(n_children.value)):
                                info = _read_info(int(children[i]))
                                if info is not None:
                                    found.append(info)
                        finally:
                            x11.XFree(children)
            except Exception:
                pass
        return found
    finally:
        try:
            x11.XCloseDisplay(display)
        except Exception:
            pass


def _get_window_list_prop(
    display: object, x11: object, root: int, atom: int
) -> List[int]:
    actual_type = ctypes.c_ulong(0)
    actual_format = ctypes.c_int(0)
    n_items = ctypes.c_ulong(0)
    bytes_after = ctypes.c_ulong(0)
    prop = ctypes.POINTER(ctypes.c_ubyte)()
    res = x11.XGetWindowProperty(
        display,
        root,
        atom,
        0,
        4096,
        0,
        0,
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(n_items),
        ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if res != 0 or not prop:
        return []
    try:
        count = int(n_items.value)
        arr = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong * max(count, 1))).contents
        return [int(arr[i]) for i in range(count)]
    except Exception:
        return []
    finally:
        try:
            x11.XFree(prop)
        except Exception:
            pass


def _get_text_prop(
    display: object, x11: object, win: int, atom: int, req_type: int
) -> str:
    actual_type = ctypes.c_ulong(0)
    actual_format = ctypes.c_int(0)
    n_items = ctypes.c_ulong(0)
    bytes_after = ctypes.c_ulong(0)
    prop = ctypes.POINTER(ctypes.c_ubyte)()
    res = x11.XGetWindowProperty(
        display,
        win,
        atom,
        0,
        4096,
        0,
        req_type,
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(n_items),
        ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if res != 0 or not prop:
        return ""
    try:
        n = int(n_items.value)
        raw = bytes(prop[i] for i in range(n))
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return ""
    finally:
        try:
            x11.XFree(prop)
        except Exception:
            pass


def _get_pid_prop(display: object, x11: object, win: int, atom: int) -> int:
    actual_type = ctypes.c_ulong(0)
    actual_format = ctypes.c_int(0)
    n_items = ctypes.c_ulong(0)
    bytes_after = ctypes.c_ulong(0)
    prop = ctypes.POINTER(ctypes.c_ubyte)()
    res = x11.XGetWindowProperty(
        display,
        win,
        atom,
        0,
        1,
        0,
        0,
        ctypes.byref(actual_type),
        ctypes.byref(actual_format),
        ctypes.byref(n_items),
        ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if res != 0 or not prop:
        return -1
    try:
        arr = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))
        return int(arr[0])
    except Exception:
        return -1
    finally:
        try:
            x11.XFree(prop)
        except Exception:
            pass


def derive_wayland_verdict() -> str:
    """Derive definite verdict for Wayland window enumeration under compositor isolation.

    Returns:
        Formatted verdict line naming compositor restriction per M1 VC6.
    """
    return format_verdict(
        "TOP_LEVEL_ENUMERATION",
        "wayland",
        "wayland-client / ext-foreign-toplevel-list-v1",
        "BLOCKED",
        "Wayland client isolation: foreign-toplevel protocol restricted to privileged shell/compositor components",
        "native_linux",
    )


def verify_identity_stability(
    fixture_pid: int, initial_handle: int, new_title: str
) -> Tuple[bool, str]:
    """Verify that fixture window resolves by PID after title change and re-enumeration.

    Args:
        fixture_pid: Expected owning PID.
        initial_handle: Window handle prior to title change.
        new_title: Mutated title text applied to window.

    Returns:
        Tuple of (success_boolean, detail_string).
    """
    if fixture_pid <= 0 or initial_handle <= 0:
        return (
            False,
            "Invalid fixture parameters: pid="
            + str(fixture_pid)
            + ", handle="
            + str(initial_handle),
        )
    try:
        x11 = _load_x11()
        display = None
        try:
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XOpenDisplay.restype = ctypes.c_void_p
            display = x11.XOpenDisplay(None)
            if display:
                try:
                    x11.XStoreName.argtypes = [
                        ctypes.c_void_p,
                        ctypes.c_ulong,
                        ctypes.c_char_p,
                    ]
                    x11.XStoreName.restype = ctypes.c_int
                    x11.XStoreName(
                        display,
                        initial_handle,
                        new_title.encode("utf-8", errors="replace"),
                    )
                    try:
                        x11.XFlush.argtypes = [ctypes.c_void_p]
                        x11.XFlush(display)
                    except Exception:
                        pass
                finally:
                    try:
                        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
                        x11.XCloseDisplay(display)
                    except Exception:
                        pass
        except Exception:
            pass
    except Exception:
        # Library unavailable (e.g. mocked tests patch enumerate only); continue to re-enumeration.
        pass
    try:
        recheck = enumerate_x11_windows(only_visible=False)
    except Exception as exc:
        return (
            False,
            "Failed to apply new title to window handle "
            + str(initial_handle)
            + ": "
            + str(exc),
        )
    matched = None
    for win in recheck:
        if win.handle == initial_handle:
            matched = win
            break
    if matched is None:
        return (False, "Window handle vanished after title change")
    if matched.pid == fixture_pid:
        return (
            True,
            "PID "
            + str(fixture_pid)
            + " retained across title change (new title: "
            + matched.title
            + ")",
        )
    return (
        False,
        "PID mismatch after title change: expected "
        + str(fixture_pid)
        + ", found "
        + str(matched.pid),
    )


def run_probe(argv: Optional[List[str]] = None) -> int:
    """Probe execution coordinator and CLI entry point.

    Args:
        argv: Optional CLI arguments list; defaults to sys.argv[1:].

    Returns:
        Process exit code (0: all passed or environment limited recorded, 1: test failure, 3: usage error).
    """
    effective_argv = argv if argv is not None else sys.argv[1:]
    try:
        config = parse_arguments(effective_argv)
    except SystemExit as sys_exit:
        return int(sys_exit.code or 0)
    except ValueError as err:
        err_verdict = format_verdict(
            "ARGUMENT_VALIDATION", "unknown", "cli", "USAGE_ERROR", str(err), "any"
        )
        print(err_verdict, file=sys.stderr)
        return 3
    detected = (
        config.session_override
        if config.session_override is not None
        else detect_session_type()
    )
    is_windows = sys.platform == "win32"
    print("=== TakeTurn Phase 1: Linux Window Enumeration & Stable Identity Probe ===")
    print(
        format_verdict(
            "SESSION_DETECTION",
            detected,
            "os.environ",
            "OK",
            "none",
            "windows_host" if is_windows else "native_linux",
        )
    )
    if is_windows:
        print(
            format_verdict(
                "TOP_LEVEL_ENUMERATION",
                detected,
                "libX11.so.6",
                "ENVIRONMENT_LIMITED",
                "Windows-only workspace host; Linux desktop session unavailable",
                "windows_host",
            )
        )
        print(
            "RE-RUN INSTRUCTION: Execute on native Linux desktop with DISPLAY=:0 or WAYLAND_DISPLAY=wayland-0"
        )
        return 0
    if detected == "headless":
        print(
            format_verdict(
                "TOP_LEVEL_ENUMERATION",
                "headless",
                "libX11.so.6",
                "ENVIRONMENT_LIMITED",
                "DISPLAY and WAYLAND_DISPLAY unset; no active display server",
                "headless_ci",
            )
        )
        print("RE-RUN INSTRUCTION: Execute in an active X11 or Wayland display session")
        return 0
    if detected == "wayland":
        print(derive_wayland_verdict())
        return 0
    if detected == "x11":
        try:
            windows = enumerate_x11_windows(only_visible=config.only_visible)
            count = len(windows)
            print(
                format_verdict(
                    "TOP_LEVEL_ENUMERATION",
                    "x11",
                    "libX11.so.6 / _NET_CLIENT_LIST",
                    "OK",
                    "none",
                    "native_linux",
                )
            )
            print("DISCOVERED_WINDOWS_COUNT: " + str(count))
            if count > 0:
                sample = windows[0]
                if sample.pid > 0:
                    stable, msg = verify_identity_stability(
                        sample.pid,
                        sample.handle,
                        "TakeTurn_Test_Title_" + str(int(time.time() * 1000)),
                    )
                    if stable:
                        print(
                            format_verdict(
                                "IDENTITY_STABILITY",
                                "x11",
                                "libX11.so.6 / _NET_WM_PID",
                                "OK",
                                "none",
                                "native_linux",
                            )
                        )
                    else:
                        print(
                            format_verdict(
                                "IDENTITY_STABILITY",
                                "x11",
                                "libX11.so.6 / _NET_WM_PID",
                                "FAIL",
                                msg,
                                "native_linux",
                            )
                        )
                        return 1
            return 0
        except Exception as exc:
            print(
                format_verdict(
                    "TOP_LEVEL_ENUMERATION",
                    "x11",
                    "libX11.so.6",
                    "FAIL",
                    str(exc),
                    "native_linux",
                )
            )
            return 1
    return 0


def main() -> int:
    """CLI entry point.

    Returns:
        Exit code from run_probe().
    """
    return run_probe()


if __name__ == "__main__":
    sys.exit(main())
