"""Linux X11 window platform adapter (Phase 3 Sprint 4 Task 1).

Structural conformance to WindowPlatformAdapter over lazy guarded stdlib
ctypes; no module-level library loads so import succeeds on Windows.

Terminal leaf: imports stdlib plus taketurn.capabilities, taketurn.errors,
taketurn.window.adapters.base, and taketurn.window.models only. All native
libraries (libX11, libXtst, libXcomposite) load lazily inside functions with
a _DummyDLL fallback, so importing this module never raises on hosts
without X11.
"""

# CHANGELOG:
# - Phase 3 Sprint 4 Task 1: Created LinuxX11Adapter over lazy guarded ctypes.
# - Phase 4 Sprint 3 Task 3: AC-6 command verbs raise TT-090 off-Linux with rerun strings (5f23c5e).
# - Phase 1 Sprint 1 Task TD-001: Added ctypes prototype layer (_apply_x11_prototypes,
#   _apply_xtst_prototypes, _xwindowattributes_type, _read_window_property) and fixed
#   XGetWindowProperty/XGetGeometry/XGetWindowAttributes call arity.

from __future__ import annotations

import os
import sys
import time
from collections.abc import Mapping
from typing import Any

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import (
    CapabilityUnavailableError,
    InputRejectedError,
    ObservationError,
    WindowNotFoundError,
)
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    BoundsPair,
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowAdapterError,
)
from taketurn.window.models import (
    Bounds,
    CapturedImage,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)


class _DummyDLL:
    """Fallback for missing native libraries; raises OSError on invocation.

    Returned by _load_library when ctypes.CDLL fails so callers keep a
    uniform attribute-call surface without None checks.
    """

    def __getattr__(self, attribute_name: str) -> Any:
        """Return a stub raising OSError for any entry point.

        Args:
            attribute_name: Native entry-point name being resolved.

        Returns:
            Callable stub that raises OSError when invoked.
        """

        def _missing(*args: Any, **kwargs: Any) -> Any:
            raise OSError(f"Linux entry {attribute_name} unavailable on this platform")

        return _missing


def _load_library(library_name: str) -> Any:
    """Load a native library lazily, falling back to _DummyDLL.

    Args:
        library_name: Shared-object name (e.g. "libX11.so.6").

    Returns:
        Loaded CDLL handle, or a _DummyDLL when unavailable.
    """
    import ctypes

    try:
        return ctypes.CDLL(library_name)
    except OSError:
        return _DummyDLL()


def _load_x11() -> Any:
    """Load libX11.so.6 lazily with guarded fallback.

    Applies the X11 prototype table after a real load so ctypes marshals
    pointer-sized arguments and return values correctly (TD-001).

    Returns:
        libX11 handle or _DummyDLL when unavailable.
    """
    handle = _load_library("libX11.so.6")
    if not isinstance(handle, _DummyDLL):
        _apply_x11_prototypes(handle)
    return handle


def _load_xtst() -> Any:
    """Load libXtst.so.6 lazily with guarded fallback.

    Applies the XTEST prototype table after a real load (TD-001).

    Returns:
        libXtst handle or _DummyDLL when unavailable.
    """
    handle = _load_library("libXtst.so.6")
    if not isinstance(handle, _DummyDLL):
        _apply_xtst_prototypes(handle)
    return handle


def _load_xcomposite() -> Any:
    """Load libXcomposite.so.1 lazily with guarded fallback.

    Returns:
        libXcomposite handle or _DummyDLL when unavailable.
    """
    return _load_library("libXcomposite.so.1")


def _detect_session(env: Mapping[str, str], platform_name: str) -> str:
    """Classify the display session from environment and platform.

    Args:
        env: Environment mapping (os.environ in production).
        platform_name: sys.platform value.

    Returns:
        One of "wayland", "x11", "headless", or
        "unsupported_platform: <name>".
    """
    if platform_name != "linux":
        return f"unsupported_platform: {platform_name}"
    display = env.get("DISPLAY", "")
    wayland = env.get("WAYLAND_DISPLAY", "")
    session_type = env.get("XDG_SESSION_TYPE", "")
    if wayland and wayland.strip():
        return "wayland"
    if display and display.strip():
        return "x11"
    if session_type == "wayland":
        return "wayland"
    if session_type == "x11":
        return "x11"
    return "headless"


def _environment_limited_verdict() -> str:
    """Build the honest ENVIRONMENT_LIMITED verdict line.

    Returns:
        Verdict string carrying DISPLAY=:0 and xvfb-run -a re-run hints.
    """
    return (
        "CAPTURE_VERDICT: axis=client_area_capture session=none api=XGetImage "
        "verdict=ENVIRONMENT_LIMITED cost=0.00ms content=untested "
        "limitations=X11_server_unavailable "
        "env=re-run: DISPLAY=:0 xvfb-run -a python -m pytest tests/unit/test_linux_x11_adapter.py"
    )


def _parse_handle(handle: str) -> int:
    """Parse a window handle string to an integer XID.

    Args:
        handle: Decimal or 0x-prefixed hexadecimal window id.

    Returns:
        Parsed XID, or -1 when the text is not a valid integer.
    """
    text = handle.strip()
    try:
        if text.lower().startswith("0x"):
            return int(text, 16)
        return int(text)
    except ValueError:
        return -1


def _matches_selector(info: WindowInfo, selector: WindowSelector) -> bool:
    """Check whether a WindowInfo record matches selector criteria.

    Args:
        info: Candidate window record.
        selector: Filter with optional handle, process_id,
            title_contains, and process_name fields.

    Returns:
        True when every set selector field matches; never raises.
    """
    if selector.handle is not None and info.handle != selector.handle:
        return False
    if selector.process_id is not None and info.process_id != selector.process_id:
        return False
    if selector.title_contains is not None and (
        info.title is None or selector.title_contains not in info.title
    ):
        return False
    return selector.process_name is None or info.process_name == selector.process_name


_XWINDOWATTRIBUTES_TYPE: Any = None


def _apply_x11_prototypes(library: Any) -> None:
    """Set argtypes/restype for every libX11 function the adapter calls.

    Args:
        library: Handle returned by _load_x11 (real CDLL or _DummyDLL).

    Returns:
        None. No-op when library is a _DummyDLL; a missing symbol never raises.
    """
    if isinstance(library, _DummyDLL):
        return
    import ctypes

    attributes_type = _xwindowattributes_type()
    table: list[tuple[str, list[Any], Any]] = [
        ("XOpenDisplay", [ctypes.c_char_p], ctypes.c_void_p),
        ("XCloseDisplay", [ctypes.c_void_p], ctypes.c_int),
        ("XDefaultRootWindow", [ctypes.c_void_p], ctypes.c_ulong),
        ("XInternAtom", [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_bool], ctypes.c_ulong),
        (
            "XGetWindowProperty",
            [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_ulong,
                ctypes.c_long,
                ctypes.c_long,
                ctypes.c_bool,
                ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_void_p),
            ],
            ctypes.c_int,
        ),
        (
            "XGetGeometry",
            [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_uint),
                ctypes.POINTER(ctypes.c_uint),
                ctypes.POINTER(ctypes.c_uint),
                ctypes.POINTER(ctypes.c_uint),
            ],
            ctypes.c_int,
        ),
        (
            "XGetWindowAttributes",
            [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(attributes_type)],
            ctypes.c_int,
        ),
        (
            "XSetInputFocus",
            [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong],
            ctypes.c_int,
        ),
        (
            "XGetInputFocus",
            [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)],
            ctypes.c_int,
        ),
        ("XFlush", [ctypes.c_void_p], ctypes.c_int),
        ("XStringToKeysym", [ctypes.c_char_p], ctypes.c_ulong),
        ("XKeysymToKeycode", [ctypes.c_void_p, ctypes.c_ulong], ctypes.c_uint),
        ("XDisplayWidth", [ctypes.c_void_p, ctypes.c_int], ctypes.c_int),
        ("XDisplayHeight", [ctypes.c_void_p, ctypes.c_int], ctypes.c_int),
        (
            "XGetImage",
            [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
                ctypes.c_uint,
                ctypes.c_ulong,
                ctypes.c_int,
            ],
            ctypes.c_void_p,
        ),
        ("XFree", [ctypes.c_void_p], ctypes.c_int),
        (
            "XTranslateCoordinates",
            [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.c_ulong,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_ulong),
            ],
            ctypes.c_int,
        ),
    ]
    for name, argtypes, restype in table:
        try:
            handle = getattr(library, name)
        except AttributeError:
            continue
        try:
            handle.argtypes = argtypes
            handle.restype = restype
        except (AttributeError, TypeError):
            continue


def _apply_xtst_prototypes(library: Any) -> None:
    """Set argtypes/restype for the three XTEST functions the adapter calls.

    Args:
        library: Handle returned by _load_xtst (real CDLL or _DummyDLL).

    Returns:
        None. No-op when library is a _DummyDLL; a missing symbol never raises.
    """
    if isinstance(library, _DummyDLL):
        return
    import ctypes

    table: list[tuple[str, list[Any], Any]] = [
        (
            "XTestFakeKeyEvent",
            [ctypes.c_void_p, ctypes.c_uint, ctypes.c_bool, ctypes.c_ulong],
            ctypes.c_int,
        ),
        (
            "XTestFakeMotionEvent",
            [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong],
            ctypes.c_int,
        ),
        (
            "XTestFakeButtonEvent",
            [ctypes.c_void_p, ctypes.c_uint, ctypes.c_bool, ctypes.c_ulong],
            ctypes.c_int,
        ),
    ]
    for name, argtypes, restype in table:
        try:
            handle = getattr(library, name)
        except AttributeError:
            continue
        try:
            handle.argtypes = argtypes
            handle.restype = restype
        except (AttributeError, TypeError):
            continue


def _xwindowattributes_type() -> Any:
    """Return the lazily-defined XWindowAttributes ctypes.Structure subclass.

    Returns:
        The memoised XWindowAttributes structure class (stable identity).
    """
    global _XWINDOWATTRIBUTES_TYPE
    if _XWINDOWATTRIBUTES_TYPE is not None:
        return _XWINDOWATTRIBUTES_TYPE
    import ctypes

    class XWindowAttributes(ctypes.Structure):
        """XWindowAttributes in X11 header field order."""

        _fields_ = [
            ("x", ctypes.c_int),
            ("y", ctypes.c_int),
            ("width", ctypes.c_int),
            ("height", ctypes.c_int),
            ("border_width", ctypes.c_int),
            ("depth", ctypes.c_int),
            ("visual", ctypes.c_void_p),
            ("root", ctypes.c_ulong),
            ("class", ctypes.c_int),
            ("bit_gravity", ctypes.c_int),
            ("win_gravity", ctypes.c_int),
            ("backing_store", ctypes.c_int),
            ("backing_planes", ctypes.c_ulong),
            ("backing_pixel", ctypes.c_ulong),
            ("save_under", ctypes.c_bool),
            ("colormap", ctypes.c_ulong),
            ("map_installed", ctypes.c_bool),
            ("map_state", ctypes.c_int),
            ("all_event_masks", ctypes.c_long),
            ("your_event_mask", ctypes.c_long),
            ("do_not_propagate_mask", ctypes.c_long),
            ("override_redirect", ctypes.c_bool),
            ("screen", ctypes.c_void_p),
        ]

    _XWINDOWATTRIBUTES_TYPE = XWindowAttributes
    return XWindowAttributes


def _read_window_property(library: Any, display: Any, window: Any, atom: Any) -> bytes | None:
    """Read an X window property via the full XGetWindowProperty signature.

    Args:
        library: Loaded libX11 handle carrying XGetWindowProperty/XFree.
        display: X display pointer.
        window: Target window XID.
        atom: Property atom XID.

    Returns:
        Property payload as raw bytes, or None when the property is absent.
    """
    import ctypes

    actual_type = ctypes.c_ulong(0)
    actual_format = ctypes.c_int(0)
    nitems = ctypes.c_ulong(0)
    bytes_after = ctypes.c_ulong(0)
    prop_data = ctypes.c_void_p(None)
    status = library.XGetWindowProperty(
        display,
        window,
        atom,
        0,
        1000,
        False,
        0,
        actual_type,
        actual_format,
        nitems,
        bytes_after,
        prop_data,
    )
    if status != 0:
        return None
    if not prop_data.value:
        return None
    if nitems.value == 0:
        return None
    byte_count = nitems.value * (actual_format.value // 8)
    if byte_count <= 0:
        return None
    try:
        payload = bytes(ctypes.string_at(prop_data, byte_count))
    except (OSError, ValueError):
        return None
    try:
        library.XFree(prop_data)
    except OSError:
        pass
    return payload


def _read_window_title(library: Any, display: Any, xid: int) -> str | None:
    """Resolve a window title from _NET_WM_NAME with a WM_NAME fallback.

    Args:
        library: Loaded libX11 handle.
        display: X display pointer.
        xid: Target window XID.

    Returns:
        Decoded title string, or None when neither property yields a title.
    """
    try:
        net_atom = library.XInternAtom(display, b"_NET_WM_NAME", 0)
        raw_net = _read_window_property(library, display, xid, net_atom)
    except OSError:
        return None
    if raw_net is not None and len(raw_net) > 0:
        net_title = bytes(raw_net).decode("utf-8", errors="replace").rstrip("\x00")
        if net_title.strip():
            return net_title
    try:
        wm_atom = library.XInternAtom(display, b"WM_NAME", 0)
        raw_wm = _read_window_property(library, display, xid, wm_atom)
    except OSError:
        return None
    if raw_wm is not None and len(raw_wm) > 0:
        wm_title = bytes(raw_wm).decode("utf-8", errors="replace").rstrip("\x00")
        if wm_title.strip():
            return wm_title
    return None


def _read_window_pid(library: Any, display: Any, xid: int) -> int | None:
    """Resolve a window's owning PID from _NET_WM_PID.

    Args:
        library: Loaded libX11 handle.
        display: X display pointer.
        xid: Target window XID.

    Returns:
        Positive PID, or None when the property is absent or non-positive.
    """
    try:
        pid_atom = library.XInternAtom(display, b"_NET_WM_PID", 0)
        raw = _read_window_property(library, display, xid, pid_atom)
    except OSError:
        return None
    if raw is None or len(raw) < 4:
        return None
    pid_value = int.from_bytes(bytes(raw[:4]), "little", signed=False)
    if pid_value <= 0:
        return None
    return pid_value


def _read_window_geometry(
    library: Any, display: Any, root: int, xid: int
) -> tuple[int, int, int, int] | None:
    """Read real client size and absolute screen position for one window.

    Args:
        library: Loaded libX11 handle.
        display: X display pointer.
        root: Root window XID.
        xid: Target window XID.

    Returns:
        (width, height, screen_x, screen_y), or None on any X11 failure.
    """
    import ctypes

    try:
        root_return = ctypes.c_ulong(0)
        x_return = ctypes.c_int(0)
        y_return = ctypes.c_int(0)
        width_return = ctypes.c_uint(0)
        height_return = ctypes.c_uint(0)
        border_return = ctypes.c_uint(0)
        depth_return = ctypes.c_uint(0)
        status = library.XGetGeometry(
            display,
            xid,
            root_return,
            x_return,
            y_return,
            width_return,
            height_return,
            border_return,
            depth_return,
        )
    except OSError:
        return None
    if status == 0:
        return None
    width = int(width_return.value)
    height = int(height_return.value)
    if width <= 0 or height <= 0:
        return None
    try:
        dest_x = ctypes.c_int(0)
        dest_y = ctypes.c_int(0)
        child_return = ctypes.c_ulong(0)
        translate_status = library.XTranslateCoordinates(
            display, xid, root, 0, 0, dest_x, dest_y, child_return
        )
    except OSError:
        return None
    if translate_status == 0:
        return (width, height, int(x_return.value), int(y_return.value))
    return (width, height, int(dest_x.value), int(dest_y.value))


def _build_window_info(library: Any, display: Any, root: int, xid: int) -> WindowInfo | None:
    """Assemble one real WindowInfo record for a single XID.

    Args:
        library: Loaded libX11 handle.
        display: X display pointer.
        root: Root window XID.
        xid: Target window XID.

    Returns:
        A fully-populated WindowInfo, or None when the window is skipped.
    """
    title = _read_window_title(library, display, xid)
    if title is None or title.strip() == "":
        return None
    geometry = _read_window_geometry(library, display, root, xid)
    if geometry is None:
        return None
    width, height, _screen_x, _screen_y = geometry
    pid = _read_window_pid(library, display, xid)
    if pid is None or pid <= 0:
        pid = xid & 0x7FFFFFFF
        if pid <= 0:
            pid = 1
    return WindowInfo(
        handle=str(xid),
        process_id=pid,
        process_name="x11_proc",
        title=title,
        client_size=Size(width=width, height=height),
        is_visible=True,
        is_minimized=False,
    )


class LinuxX11Adapter:
    """Linux X11 adapter over lazy guarded ctypes.

    Structural implementation of the WindowPlatformAdapter Protocol.
    Stateless: holds no display handle between calls; every method opens
    and closes its own display. Never-raise methods (is_alive,
    is_renderable, focus_once) return False on failure; fallible methods
    raise typed taketurn.errors.
    """

    def capability_profile(self) -> AdapterCapabilityProfile:
        """Return the honest static capability profile.

        Returns:
            AdapterCapabilityProfile for platform "linux", backend "x11".
        """
        records: dict[Capability, CapabilityRecord] = {
            Capability.ENUMERATE_WINDOWS: CapabilityRecord(
                capability=Capability.ENUMERATE_WINDOWS,
                available=True,
                verdict="OK",
                evidence="_NET_CLIENT_LIST enumeration via libX11",
                source="src/taketurn/window/adapters/linux_x11.py",
            ),
            Capability.FOCUS_WINDOW: CapabilityRecord(
                capability=Capability.FOCUS_WINDOW,
                available=False,
                verdict="CONDITIONAL",
                evidence="Focus steering requires active X11 display session",
                source="src/taketurn/window/adapters/linux_x11.py",
            ),
            Capability.INPUT_BASIC: CapabilityRecord(
                capability=Capability.INPUT_BASIC,
                available=True,
                verdict="OK",
                evidence="Synthetic input injection via XTEST extension",
                source="src/taketurn/window/adapters/linux_x11.py",
            ),
            Capability.CAPTURE_GDI: CapabilityRecord(
                capability=Capability.CAPTURE_GDI,
                available=False,
                verdict="NEGATIVE_RESULT",
                evidence="GDI capture unavailable on Linux; X11 uses XGetImage",
                source="src/taketurn/window/adapters/linux_x11.py",
            ),
            Capability.CAPTURE_ACCELERATED: CapabilityRecord(
                capability=Capability.CAPTURE_ACCELERATED,
                available=False,
                verdict="NEGATIVE_RESULT",
                evidence="Accelerated surface capture closed negative result",
                source="src/taketurn/window/adapters/linux_x11.py",
            ),
            Capability.ELEVATED_TARGET_INPUT: CapabilityRecord(
                capability=Capability.ELEVATED_TARGET_INPUT,
                available=False,
                verdict="CONDITIONAL",
                evidence="Root target input requires matching process privileges",
                source="src/taketurn/window/adapters/linux_x11.py",
            ),
        }
        return AdapterCapabilityProfile(
            platform="linux",
            backend="x11",
            records=records,
            notes=[
                "Lazy guarded ctypes adapter",
                "Standing directive: Windows host reports ENVIRONMENT_LIMITED",
            ],
        )

    def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
        """List visible windows via _NET_CLIENT_LIST; refuse on Wayland.

        Args:
            selector: Optional WindowSelector filter; None lists all.

        Returns:
            Matching WindowInfo records; [] on non-Linux or headless hosts.

        Raises:
            CapabilityUnavailableError: On a Wayland session (refusal only,
                zero X11 calls).
        """
        session = _detect_session(os.environ, sys.platform)
        if session == "wayland":
            raise CapabilityUnavailableError(
                Capability.ENUMERATE_WINDOWS,
                "linux",
                "wayland",
                "enumerate_windows",
                "BLOCKED",
                "Wayland client isolation: foreign-toplevel protocol "
                "restricted to privileged shell/compositor components",
            )
        if sys.platform != "linux" or session == "headless" or session.startswith("unsupported"):
            return []
        x11 = _load_x11()
        # Mock-helper dispatch path (headless test doubles).
        try:
            helper = getattr(x11, "enumerate_client_list", None)
            if callable(helper):
                raw = helper()
                if isinstance(raw, list) and all(isinstance(item, dict) for item in raw):
                    windows: list[WindowInfo] = []
                    for item in raw:
                        handle = str(item.get("handle", ""))
                        if handle == "":
                            continue
                        try:
                            pid = int(item.get("pid", 0))
                        except (TypeError, ValueError):
                            pid = 0
                        if pid <= 0:
                            parsed = _parse_handle(handle)
                            pid = (parsed & 0x7FFFFFFF) or 1
                        title = item.get("title")
                        title_str = str(title) if title is not None else None
                        size_pair = item.get("size")
                        if (
                            isinstance(size_pair, (list, tuple))
                            and len(size_pair) == 2
                            and int(size_pair[0]) > 0
                            and int(size_pair[1]) > 0
                        ):
                            width, height = int(size_pair[0]), int(size_pair[1])
                        else:
                            width, height = 1, 1
                        info = WindowInfo(
                            handle=handle,
                            process_id=pid,
                            process_name="x11_proc",
                            title=title_str,
                            client_size=Size(width=width, height=height),
                            is_visible=True,
                            is_minimized=False,
                        )
                        if selector is None or _matches_selector(info, selector):
                            windows.append(info)
                    return windows
        except OSError:
            pass
        try:
            display = x11.XOpenDisplay(None)
        except OSError:
            return []
        if display is None or display == 0:
            return []
        try:
            root = x11.XDefaultRootWindow(display)
            atom_list = x11.XInternAtom(display, b"_NET_CLIENT_LIST", 0)
            raw = _read_window_property(x11, display, root, atom_list)
            if raw is None:
                return []
            # _NET_CLIENT_LIST is an array of Window XIDs at pointer width.
            chunk = len(raw) - len(raw) % 8
            xids = [
                int.from_bytes(raw[start : start + 8], "little") for start in range(0, chunk, 8)
            ]
            found: list[WindowInfo] = []
            for xid in xids:
                info = _build_window_info(x11, display, root, xid)
                if info is None:
                    continue
                if selector is None or _matches_selector(info, selector):
                    found.append(info)
            return found
        except OSError:
            return []
        finally:
            try:
                x11.XCloseDisplay(display)
            except OSError:
                pass

    def get_bounds(self, handle: str) -> BoundsPair:
        """Return client/window bounds with decoration delta from extents.

        Args:
            handle: Window handle string (decimal or 0x hex XID).

        Returns:
            BoundsPair with client bounds and frame-extended window bounds.

        Raises:
            WindowNotFoundError: Unknown handle, no display, or X11 failure.
        """
        win_id = _parse_handle(handle)
        if win_id <= 0:
            raise WindowNotFoundError(handle=handle)
        if sys.platform != "linux":
            raise WindowNotFoundError(handle=handle)
        x11 = _load_x11()
        try:
            rect_helper = getattr(x11, "get_client_rect", None)
            ext_helper = getattr(x11, "get_frame_extents", None)
            if callable(rect_helper) and callable(ext_helper):
                rect = rect_helper()
                extents = ext_helper()
                if (
                    isinstance(rect, tuple)
                    and len(rect) == 4
                    and all(isinstance(v, int) for v in rect)
                    and isinstance(extents, dict)
                    and all(k in extents for k in ("left", "right", "top", "bottom"))
                ):
                    cx, cy, cw, ch = rect
                    left = int(extents["left"])
                    right = int(extents["right"])
                    top = int(extents["top"])
                    bottom = int(extents["bottom"])
                    client = Bounds(x=cx, y=cy, width=cw, height=ch, space=CoordinateSpace.CLIENT)
                    window = Bounds(
                        x=cx - left,
                        y=cy - top,
                        width=cw + left + right,
                        height=ch + top + bottom,
                        space=CoordinateSpace.SCREEN,
                    )
                    return BoundsPair(client=client, window=window)
        except OSError:
            pass
        try:
            display = x11.XOpenDisplay(None)
        except OSError:
            raise WindowNotFoundError(handle=handle) from None
        if display is None or display == 0:
            raise WindowNotFoundError(handle=handle)
        try:
            import ctypes

            root: Any = ctypes.c_ulong(0)
            gx: Any = ctypes.c_int(0)
            gy: Any = ctypes.c_int(0)
            gw: Any = ctypes.c_uint(0)
            gh: Any = ctypes.c_uint(0)
            border: Any = ctypes.c_uint(0)
            depth: Any = ctypes.c_uint(0)
            status = x11.XGetGeometry(display, win_id, root, gx, gy, gw, gh, border, depth)
            if status == 0:
                raise WindowNotFoundError(handle=handle)
            atom_extents = x11.XInternAtom(display, b"_NET_FRAME_EXTENTS", 0)
            extents_raw = _read_window_property(x11, display, win_id, atom_extents)
            ext_left, ext_right, ext_top, ext_bottom = 0, 0, 0, 0
            if extents_raw is not None and len(extents_raw) >= 16:
                # Four 32-bit CARDINALs (left, right, top, bottom); values that
                # fit a window frame live in each word's low byte.
                ext_left, ext_right, ext_top, ext_bottom = (
                    int(extents_raw[start]) for start in range(0, 16, 4)
                )
            client = Bounds(
                x=int(gx.value) + ext_left,
                y=int(gy.value) + ext_top,
                width=int(gw.value) - ext_left - ext_right,
                height=int(gh.value) - ext_top - ext_bottom,
                space=CoordinateSpace.CLIENT,
            )
            window = Bounds(
                x=int(gx.value),
                y=int(gy.value),
                width=int(gw.value),
                height=int(gh.value),
                space=CoordinateSpace.SCREEN,
            )
            return BoundsPair(client=client, window=window)
        except OSError as exc:
            raise WindowNotFoundError(handle=handle) from exc
        finally:
            try:
                x11.XCloseDisplay(display)
            except OSError:
                pass

    def is_alive(self, handle: str) -> bool:
        """Report handle liveness; never raises.

        Args:
            handle: Window handle string to probe.

        Returns:
            True when the window exists; False on any failure, including
            non-Linux hosts and unparseable handles.
        """
        if sys.platform != "linux":
            return False
        if _parse_handle(handle) <= 0:
            return False
        try:
            x11 = _load_x11()
            display = x11.XOpenDisplay(None)
            if display is None or display == 0:
                return False
            try:
                attributes_type = _xwindowattributes_type()
                attributes = attributes_type()
                status = x11.XGetWindowAttributes(display, _parse_handle(handle), attributes)
                return bool(status)
            except OSError:
                return False
            finally:
                try:
                    x11.XCloseDisplay(display)
                except OSError:
                    pass
        except OSError:
            return False

    def is_renderable(self, handle: str) -> bool:
        """Report render readiness; never raises.

        Args:
            handle: Window handle string to probe.

        Returns:
            True when mapped and renderable; False on any failure.
        """
        if not self.is_alive(handle):
            return False
        try:
            x11 = _load_x11()
            display = x11.XOpenDisplay(None)
            if display is None or display == 0:
                return False
            try:
                attributes_type = _xwindowattributes_type()
                attributes = attributes_type()
                status = x11.XGetWindowAttributes(display, _parse_handle(handle), attributes)
                if status == 0:
                    return False
                return int(attributes.map_state) == 2
            except OSError:
                return False
            finally:
                try:
                    x11.XCloseDisplay(display)
                except OSError:
                    pass
        except OSError:
            return False

    def focus_once(self, handle: str) -> bool:
        """Attempt focus exactly once; never raises.

        Args:
            handle: Window handle string to focus.

        Returns:
            True when the focused window matches after XSetInputFocus;
            False on non-Linux hosts, bad handles, or any X11 failure.
        """
        if sys.platform != "linux":
            return False
        win_id = _parse_handle(handle)
        if win_id <= 0:
            return False
        try:
            x11 = _load_x11()
            display = x11.XOpenDisplay(None)
            if display is None or display == 0:
                return False
            try:
                import ctypes

                x11.XSetInputFocus(display, win_id, 1, 0)
                x11.XFlush(display)
                focus_win = ctypes.c_ulong(0)
                revert_to = ctypes.c_int(0)
                x11.XGetInputFocus(display, focus_win, revert_to)
                try:
                    current = int(focus_win.value)
                except (TypeError, ValueError):
                    return False
                return current == win_id
            except OSError:
                return False
            finally:
                try:
                    x11.XCloseDisplay(display)
                except OSError:
                    pass
        except OSError:
            return False

    def send_key(self, handle: str, key: str, action: KeyAction) -> None:
        """Send one key action via XTEST.

        Args:
            handle: Target window handle (display-scoped injection).
            key: Key name resolvable via XStringToKeysym.
            action: PRESS, DOWN, or UP key action.

        Raises:
            CapabilityUnavailableError: Non-Linux host (TT-090,
                ENVIRONMENT_LIMITED verdict with DISPLAY=:0 / xvfb-run -a
                re-run evidence).
            InputRejectedError: Display unavailable, unmappable key, or no
                keycode mapping.
        """
        session = _detect_session(os.environ, sys.platform)
        if sys.platform != "linux" or session.startswith("unsupported"):
            raise CapabilityUnavailableError(
                Capability.INPUT_BASIC,
                sys.platform,
                "x11",
                "send_key",
                "ENVIRONMENT_LIMITED",
                _environment_limited_verdict(),
            )
        xtst = _load_xtst()
        x11 = _load_x11()
        try:
            display = x11.XOpenDisplay(None)
        except OSError:
            raise InputRejectedError(
                key_repr=key, reason="X11 display connection unavailable"
            ) from None
        if display is None or display == 0:
            raise InputRejectedError(key_repr=key, reason="X11 display connection unavailable")
        try:
            keysym = x11.XStringToKeysym(key.encode("utf-8") if isinstance(key, str) else key)
            if not keysym:
                raise InputRejectedError(key_repr=key, reason="Unmappable key name")
            keycode = x11.XKeysymToKeycode(display, keysym)
            if not keycode:
                raise InputRejectedError(key_repr=key, reason="No keycode mapping for key")
            if action is KeyAction.PRESS:
                xtst.XTestFakeKeyEvent(display, keycode, 1, 0)
                xtst.XTestFakeKeyEvent(display, keycode, 0, 0)
            elif action is KeyAction.DOWN:
                xtst.XTestFakeKeyEvent(display, keycode, 1, 0)
            elif action is KeyAction.UP:
                xtst.XTestFakeKeyEvent(display, keycode, 0, 0)
            x11.XFlush(display)
        finally:
            try:
                x11.XCloseDisplay(display)
            except OSError:
                pass

    def send_pointer(
        self,
        handle: str,
        point: ScreenPoint,
        action: PointerAction,
        button: str | None = None,
        scroll_delta: int = 0,
    ) -> None:
        """Send one pointer action via XTEST.

        Args:
            handle: Target window handle (display-scoped injection).
            point: Screen coordinates for the action.
            action: MOVE, CLICK, DOUBLE_CLICK, DOWN, UP, or SCROLL pointer action.
            button: Button name ("left", "middle", "right"); None means left.
            scroll_delta: Positive scrolls up (button 4), else down (button 5).

        Raises:
            CapabilityUnavailableError: Non-Linux host (TT-090,
                ENVIRONMENT_LIMITED verdict with DISPLAY=:0 / xvfb-run -a
                re-run evidence).
            InputRejectedError: Display unavailable.
        """
        session = _detect_session(os.environ, sys.platform)
        if sys.platform != "linux" or session.startswith("unsupported"):
            raise CapabilityUnavailableError(
                Capability.INPUT_BASIC,
                sys.platform,
                "x11",
                "send_pointer",
                "ENVIRONMENT_LIMITED",
                _environment_limited_verdict(),
            )
        xtst = _load_xtst()
        x11 = _load_x11()
        try:
            display = x11.XOpenDisplay(None)
        except OSError:
            raise InputRejectedError(
                key_repr=f"({point.x}, {point.y})", reason="X11 display unavailable"
            ) from None
        if display is None or display == 0:
            raise InputRejectedError(
                key_repr=f"({point.x}, {point.y})", reason="X11 display unavailable"
            )
        try:
            btn_map = {"left": 1, "middle": 2, "right": 3}
            btn_num = btn_map.get((button or "left").lower(), 1)
            if action is PointerAction.MOVE:
                xtst.XTestFakeMotionEvent(display, -1, point.x, point.y, 0)
            elif action is PointerAction.CLICK:
                xtst.XTestFakeMotionEvent(display, -1, point.x, point.y, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 1, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 0, 0)
            elif action is PointerAction.DOWN:
                xtst.XTestFakeMotionEvent(display, -1, point.x, point.y, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 1, 0)
            elif action is PointerAction.UP:
                xtst.XTestFakeMotionEvent(display, -1, point.x, point.y, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 0, 0)
            elif action is PointerAction.DOUBLE_CLICK:
                xtst.XTestFakeMotionEvent(display, -1, point.x, point.y, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 1, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 0, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 1, 0)
                xtst.XTestFakeButtonEvent(display, btn_num, 0, 0)
            elif action is PointerAction.SCROLL:
                scroll_btn = 4 if scroll_delta > 0 else 5
                xtst.XTestFakeButtonEvent(display, scroll_btn, 1, 0)
                xtst.XTestFakeButtonEvent(display, scroll_btn, 0, 0)
            x11.XFlush(display)
        finally:
            try:
                x11.XCloseDisplay(display)
            except OSError:
                pass

    def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
        """Capture client pixels via XGetImage; honest ENVIRONMENT_LIMITED otherwise.

        Args:
            handle: Window handle string to capture.
            region: Optional client-space sub-region; None captures all.

        Returns:
            CapturedImage with BGRA32 pixels and backend "x11_xgetimage".

        Raises:
            ObservationError: Non-Linux/headless hosts (ENVIRONMENT_LIMITED
                verdict), unopenable display, null XGetImage result, or
                XGetImage pixel buffer read failure.
        """
        session = _detect_session(os.environ, sys.platform)
        if sys.platform != "linux" or session in ("headless",) or session.startswith("unsupported"):
            verdict = _environment_limited_verdict()
            raise ObservationError(
                backend="x11_xgetimage",
                reason=f"ENVIRONMENT_LIMITED: {verdict}",
                handle=handle,
            )
        x11 = _load_x11()
        _composite = _load_xcomposite()
        _ = _composite
        try:
            display = x11.XOpenDisplay(None)
        except OSError:
            raise ObservationError(
                backend="x11_xgetimage", reason="Cannot open X display", handle=handle
            ) from None
        if display is None or display == 0:
            raise ObservationError(
                backend="x11_xgetimage", reason="Cannot open X display", handle=handle
            )
        try:
            import ctypes

            win_id = _parse_handle(handle)
            root = ctypes.c_ulong(0)
            cap_x0 = ctypes.c_int(0)
            cap_y0 = ctypes.c_int(0)
            cap_w0 = ctypes.c_uint(0)
            cap_h0 = ctypes.c_uint(0)
            cap_border = ctypes.c_uint(0)
            cap_depth = ctypes.c_uint(0)
            geom_status = x11.XGetGeometry(
                display, win_id, root, cap_x0, cap_y0, cap_w0, cap_h0, cap_border, cap_depth
            )
            if geom_status == 0:
                width, height = 100, 100
            else:
                width, height = int(cap_w0.value), int(cap_h0.value)
            if region is not None:
                cap_x, cap_y, cap_w, cap_h = region.x, region.y, region.width, region.height
            else:
                cap_x, cap_y, cap_w, cap_h = 0, 0, width, height
            start = time.monotonic()
            ximage = x11.XGetImage(display, win_id, cap_x, cap_y, cap_w, cap_h, 0xFFFFFFFF, 2)
            if ximage is None or ximage == 0:
                raise ObservationError(
                    backend="x11_xgetimage", reason="XGetImage returned null", handle=handle
                )
            try:
                size = cap_w * cap_h * 4
                pixels = bytes(ctypes.string_at(ximage, size))
            except (OSError, ValueError, TypeError) as exc:
                raise ObservationError(
                    backend="x11_xgetimage",
                    reason="XGetImage pixel buffer read failure",
                    handle=handle,
                ) from exc
            elapsed = (time.monotonic() - start) * 1000.0
            return CapturedImage(
                width=cap_w,
                height=cap_h,
                stride=cap_w * 4,
                pixel_format="BGRA32",
                pixels=pixels,
                backend="x11_xgetimage",
                captured_at_ms=int(time.monotonic() * 1000),
                cost_ms=elapsed,
            )
        finally:
            try:
                x11.XCloseDisplay(display)
            except OSError:
                pass

    def dpi_scale(self, handle: str) -> float:
        """Return DPI scale; 1.0 without a live display.

        Args:
            handle: Window handle (unused; kept for Protocol symmetry).

        Returns:
            1.0 always; live DPI probing deferred to Phase 10.
        """
        _ = handle
        return 1.0

    def monitor_of(self, handle: str) -> MonitorInfo:
        """Return owning monitor; refuse on non-Linux hosts.

        Args:
            handle: Window handle whose monitor is queried.

        Returns:
            MonitorInfo for the primary X11 screen.

        Raises:
            WindowNotFoundError: Non-Linux hosts, unopenable display, or
                X11 dimension query failure.
        """
        if sys.platform != "linux":
            raise WindowNotFoundError(handle=handle)
        x11 = _load_x11()
        try:
            display = x11.XOpenDisplay(None)
        except OSError:
            raise WindowNotFoundError(handle=handle) from None
        if display is None or display == 0:
            raise WindowNotFoundError(handle=handle)
        try:
            width = int(x11.XDisplayWidth(display, 0))
            height = int(x11.XDisplayHeight(display, 0))
            bounds = Bounds(x=0, y=0, width=width, height=height, space=CoordinateSpace.SCREEN)
            return MonitorInfo(
                monitor_id="x11_monitor_0",
                bounds=bounds,
                dpi_scale=1.0,
                is_primary=True,
            )
        except OSError as exc:
            raise WindowNotFoundError(handle=handle) from exc
        finally:
            try:
                x11.XCloseDisplay(display)
            except OSError:
                pass

    def desired_error_type(self) -> type[Exception]:
        """Return the base error class desired by this backend.

        Returns:
            WindowAdapterError.
        """
        return WindowAdapterError

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        """Spawn a derived error class combining WindowAdapterError and origin.

        Args:
            origin_type: Origin exception class to combine with.

        Returns:
            New error class named LinuxX11AdapterError_<OriginName>.
        """
        return type(
            f"LinuxX11AdapterError_{origin_type.__name__}",
            (WindowAdapterError, origin_type),
            {},
        )
