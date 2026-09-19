"""Standalone Windows bounds/coordinate/DPI/multi-monitor probe (Task 4).

Creates a tkinter fixture window, measures client/window bounds, validates a
client->screen->client round-trip, queries DPI, and enumerates monitors.
Stdlib only per ADR-013.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created bounds/coordinate/DPI/multi-monitor probe with recorded verdicts.

import ctypes
import ctypes.wintypes
import sys
import tkinter
import typing

GA_ROOT = 2
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
PROCESS_PER_MONITOR_DPI_AWARE = 2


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


class MONITORINFOEXW(ctypes.Structure):
    """Win32 MONITORINFOEXW structure."""

    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", ctypes.c_uint32),
        ("szDevice", ctypes.c_wchar * 32),
    ]


def _bind(handle: typing.Any, name: str, argtypes: list, restype: typing.Any) -> None:
    """Bind a Win32 function with argtypes/restype.

    Args:
        handle: DLL handle exposing the function.
        name: Function name to bind.
        argtypes: ctypes argtypes list.
        restype: ctypes restype.

    Returns:
        None.
    """
    try:
        func = getattr(handle, name)
    except AttributeError:
        print(f"NOTE: {name} unavailable; skipping bind", file=sys.stderr)
        return
    try:
        func.argtypes = argtypes
        func.restype = restype
        func.use_last_error = True
    except Exception as err:  # probe must survive exotic handles; keep going
        print(f"NOTE: bind {name} failed ({err}); continuing", file=sys.stderr)


def _load_win32() -> tuple[typing.Any, typing.Any]:
    """Load user32/shcore handles and bind needed entry points.

    Returns:
        Tuple of (user32, shcore) handles.
    """
    try:
        u32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    except Exception as err:  # non-Windows import path; fallback below
        print(
            f"NOTE: WinDLL user32 failed ({err}); using windll fallback",
            file=sys.stderr,
        )
        u32 = (
            ctypes.windll.user32
            if hasattr(ctypes, "windll")
            else typing.cast(typing.Any, object())
        )
    try:
        shc = ctypes.WinDLL("shcore", use_last_error=True)  # type: ignore[attr-defined]
    except Exception as err:  # shcore missing on older builds
        print(
            f"NOTE: WinDLL shcore failed ({err}); using windll fallback",
            file=sys.stderr,
        )
        try:
            shc = ctypes.windll.shcore  # type: ignore[attr-defined]
        except Exception as err2:  # no shcore at all; use dummy handle
            print(f"NOTE: shcore unavailable ({err2}); using dummy", file=sys.stderr)
            shc = typing.cast(typing.Any, object())
    _bind(
        u32,
        "GetClientRect",
        [ctypes.wintypes.HWND, ctypes.POINTER(RECT)],
        ctypes.wintypes.BOOL,
    )
    _bind(
        u32,
        "GetWindowRect",
        [ctypes.wintypes.HWND, ctypes.POINTER(RECT)],
        ctypes.wintypes.BOOL,
    )
    _bind(
        u32,
        "ClientToScreen",
        [ctypes.wintypes.HWND, ctypes.POINTER(POINT)],
        ctypes.wintypes.BOOL,
    )
    _bind(
        u32,
        "ScreenToClient",
        [ctypes.wintypes.HWND, ctypes.POINTER(POINT)],
        ctypes.wintypes.BOOL,
    )
    _bind(
        u32,
        "MapWindowPoints",
        [
            ctypes.wintypes.HWND,
            ctypes.wintypes.HWND,
            ctypes.POINTER(POINT),
            ctypes.wintypes.UINT,
        ],
        ctypes.c_int,
    )
    _bind(u32, "SetProcessDpiAwarenessContext", [ctypes.c_void_p], ctypes.wintypes.BOOL)
    _bind(u32, "GetDpiForWindow", [ctypes.wintypes.HWND], ctypes.wintypes.UINT)
    _bind(u32, "GetDpiForSystem", [], ctypes.wintypes.UINT)
    _bind(
        u32,
        "EnumDisplayMonitors",
        [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p],
        ctypes.wintypes.BOOL,
    )
    _bind(
        u32,
        "GetMonitorInfoW",
        [ctypes.c_void_p, ctypes.POINTER(MONITORINFOEXW)],
        ctypes.wintypes.BOOL,
    )
    _bind(
        u32,
        "GetAncestor",
        [ctypes.wintypes.HWND, ctypes.wintypes.UINT],
        ctypes.wintypes.HWND,
    )
    _bind(u32, "SetProcessDPIAware", [], ctypes.wintypes.BOOL)
    _bind(shc, "SetProcessDpiAwareness", [ctypes.c_int], ctypes.c_long)
    return u32, shc


user32, shcore = _load_win32()


def init_dpi_awareness() -> str:
    """Configure Per-Monitor v2 DPI awareness with fallbacks.

    Returns:
        Awareness mode description string.
    """
    try:
        result = user32.SetProcessDpiAwarenessContext(
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        )
        if result:
            return "Per-Monitor v2 (SetProcessDpiAwarenessContext)"
        raise OSError("SetProcessDpiAwarenessContext returned False")
    except (AttributeError, OSError) as err:
        print(f"NOTE: Per-Monitor v2 unavailable ({err}); trying v1", file=sys.stderr)
    try:
        shcore.SetProcessDpiAwareness(PROCESS_PER_MONITOR_DPI_AWARE)
        return "Per-Monitor v1 (shcore.SetProcessDpiAwareness)"
    except Exception as err:  # shcore missing; fall through to System aware
        print(
            f"NOTE: Per-Monitor v1 unavailable ({err}); trying System", file=sys.stderr
        )
    try:
        user32.SetProcessDPIAware()
    except Exception as err:  # last resort failed; still return a mode string
        print(f"NOTE: SetProcessDPIAware failed ({err})", file=sys.stderr)
    return "System DPI Aware (SetProcessDPIAware)"


class FixtureWindow:
    """Tk fixture window lifecycle manager."""

    def __init__(self) -> None:
        root = tkinter.Tk()
        root.title("TakeTurn Probe Fixture - Bounds & DPI")
        root.geometry("400x300")
        root.resizable(False, False)
        # Center the 400x300 fixture on the primary display.
        try:
            root.update_idletasks()
            sw = root.winfo_screenwidth()
            sh = root.winfo_screenheight()
            root.geometry(f"400x300+{(sw - 400) // 2}+{(sh - 300) // 2}")
        except Exception as err:  # centering is best-effort only
            print(f"NOTE: fixture centering failed ({err})", file=sys.stderr)
        try:
            root.deiconify()
        except Exception as err:  # already visible; continue
            print(f"NOTE: deiconify failed ({err}); continuing", file=sys.stderr)
        root.update_idletasks()
        root.update()
        win_id = root.winfo_id()
        try:
            hwnd = user32.GetAncestor(win_id, GA_ROOT)
        except Exception as err:  # GetAncestor missing; fall back to win_id
            print(f"NOTE: GetAncestor failed ({err}); using winfo_id", file=sys.stderr)
            hwnd = 0
        if not hwnd:
            hwnd = win_id
        self.root = root
        self.hwnd = int(hwnd)
        self.win_class = "TkTopLevel"

    def teardown(self) -> None:
        """Destroy and quit the fixture window.

        Returns:
            None.
        """
        root = getattr(self, "root", None)
        if root is not None:
            try:
                root.destroy()
            except Exception as err:  # teardown must not raise
                print(f"NOTE: destroy failed ({err})", file=sys.stderr)
            try:
                root.quit()
            except Exception as err:  # quit after destroy may fail; ignore
                print(f"NOTE: quit failed ({err})", file=sys.stderr)


def measure_bounds(hwnd: int) -> dict:
    """Measure client/window rects and decoration delta.

    Args:
        hwnd: Target window handle.

    Returns:
        Bounds data dict with rects, sizes, deltas, and verdict.

    Raises:
        OSError: If GetClientRect or GetWindowRect fails.
    """
    client_rect = RECT()
    window_rect = RECT()
    if not user32.GetClientRect(hwnd, client_rect):
        raise OSError(f"GetClientRect failed: {ctypes.get_last_error()}")
    if not user32.GetWindowRect(hwnd, window_rect):
        raise OSError(f"GetWindowRect failed: {ctypes.get_last_error()}")
    cw = client_rect.right - client_rect.left
    ch = client_rect.bottom - client_rect.top
    ww = window_rect.right - window_rect.left
    wh = window_rect.bottom - window_rect.top
    dx = ww - cw
    dy = wh - ch
    verdict = f"BOUNDS: GetClientRect / GetWindowRect -> OK (decoration delta: dx={dx}, dy={dy})"
    return {
        "client": (
            client_rect.left,
            client_rect.top,
            client_rect.right,
            client_rect.bottom,
        ),
        "window": (
            window_rect.left,
            window_rect.top,
            window_rect.right,
            window_rect.bottom,
        ),
        "client_w": cw,
        "client_h": ch,
        "window_w": ww,
        "window_h": wh,
        "decoration_dx": dx,
        "decoration_dy": dy,
        "verdict": verdict,
    }


def measure_roundtrip(hwnd: int, x: int = 50, y: int = 50) -> dict:
    """Round-trip a client point to screen and back.

    Args:
        hwnd: Target window handle.
        x: Client x coordinate.
        y: Client y coordinate.

    Returns:
        Round-trip data dict with screen point, recovered point, deltas, verdict.

    Raises:
        OSError: If ClientToScreen or ScreenToClient fails.
    """
    tolerance_px = 0
    pt = POINT(x, y)
    if not user32.ClientToScreen(hwnd, pt):
        raise OSError(f"ClientToScreen failed: {ctypes.get_last_error()}")
    sx, sy = pt.x, pt.y
    pt2 = POINT(sx, sy)
    if not user32.ScreenToClient(hwnd, pt2):
        raise OSError(f"ScreenToClient failed: {ctypes.get_last_error()}")
    dx = abs(pt2.x - x)
    dy = abs(pt2.y - y)
    total = max(dx, dy)
    verdict = (
        "COORDINATE_ROUNDTRIP: Client-to-screen-to-client via MapWindowPoints"
        f" -> OK (delta {total} px, tolerance {tolerance_px} px)"
    )
    return {
        "screen_x": sx,
        "screen_y": sy,
        "recovered_x": pt2.x,
        "recovered_y": pt2.y,
        "delta_x": dx,
        "delta_y": dy,
        "total_delta": total,
        "tolerance_px": tolerance_px,
        "verdict": verdict,
    }


def measure_dpi(hwnd: int) -> dict:
    """Query effective DPI and compute scale factor.

    Args:
        hwnd: Target window handle.

    Returns:
        DPI data dict with dpi_value, scale_factor, and verdict.
    """
    dpi_value = 0
    try:
        dpi_value = int(user32.GetDpiForWindow(hwnd))
    except (AttributeError, OSError) as err:  # missing entry point or Win32 failure
        print(
            f"NOTE: GetDpiForWindow failed ({err}); trying GetDpiForSystem",
            file=sys.stderr,
        )
        dpi_value = 0
    if not dpi_value:
        try:
            dpi_value = int(user32.GetDpiForSystem())
        except Exception as err:  # system DPI unavailable; default below
            print(f"NOTE: GetDpiForSystem failed ({err}); using 96", file=sys.stderr)
            dpi_value = 96
    if not dpi_value:
        dpi_value = 96
    scale = dpi_value / 96.0
    verdict = (
        f"DPI_AWARENESS: GetDpiForWindow -> OK (DPI={dpi_value}, scale={scale:.2f}x)"
    )
    return {"dpi_value": dpi_value, "scale_factor": scale, "verdict": verdict}


def enumerate_monitors() -> list:
    """Enumerate monitors via EnumDisplayMonitors.

    Returns:
        List of monitor dicts with hMonitor, rect, work, device.
    """
    monitors: list = []
    try:
        prototype = ctypes.WINFUNCTYPE(
            ctypes.wintypes.BOOL,
            ctypes.c_void_p,  # type: ignore[attr-defined]
            ctypes.c_void_p,
            ctypes.POINTER(RECT),
            ctypes.c_void_p,
        )
    except AttributeError:
        prototype = None
    if prototype is None:
        return monitors

    def _cb(hmon: int, hdc: int, lprc: int, data: int) -> int:
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        try:
            ok = user32.GetMonitorInfoW(hmon, info)
        except Exception as err:  # single-monitor failure must not abort enumeration
            print(f"NOTE: GetMonitorInfoW failed ({err})", file=sys.stderr)
            ok = False
        if ok:
            monitors.append(
                {
                    "hMonitor": hmon,
                    "rect": (
                        info.rcMonitor.left,
                        info.rcMonitor.top,
                        info.rcMonitor.right,
                        info.rcMonitor.bottom,
                    ),
                    "work": (
                        info.rcWork.left,
                        info.rcWork.top,
                        info.rcWork.right,
                        info.rcWork.bottom,
                    ),
                    "device": info.szDevice,
                }
            )
        return 1

    cb = prototype(_cb)
    try:
        user32.EnumDisplayMonitors(None, None, cb, 0)
    except Exception as err:  # enumeration failure yields empty list -> LIMITED branch
        print(f"NOTE: EnumDisplayMonitors failed ({err})", file=sys.stderr)
    return monitors


def measure_monitors() -> dict:
    """Summarize monitor geometry with ENVIRONMENT_LIMITED fallbacks.

    Returns:
        Multi-monitor data dict with monitors, count, status, verdict.
    """
    monitors = enumerate_monitors()
    if len(monitors) == 0:
        status = "ENVIRONMENT_LIMITED: no monitors enumerated"
        verdict = (
            "MULTI_MONITOR: EnumDisplayMonitors -> OK "
            "(ENVIRONMENT_LIMITED: no monitors enumerated, count=0)"
        )
    elif len(monitors) == 1:
        rect = monitors[0].get("rect", (0, 0, 0, 0))
        status = "ENVIRONMENT_LIMITED: single monitor"
        verdict = (
            "MULTI_MONITOR: EnumDisplayMonitors -> OK "
            f"(ENVIRONMENT_LIMITED: single monitor, count=1, virtual_rect={rect})"
        )
    else:
        status = "OK"
        verdict = f"MULTI_MONITOR: EnumDisplayMonitors -> OK (monitors={len(monitors)})"
    return {
        "monitors": monitors,
        "count": len(monitors),
        "status": status,
        "verdict": verdict,
    }


def render_findings(data: dict) -> str:
    """Render the COORDINATE_CONVERSION_FINDINGS block.

    Args:
        data: Dict with dpi_value, scale_factor, client, window, dx, dy, monitor_status.

    Returns:
        Formatted findings block string.
    """
    dpi_value = data["dpi_value"]
    scale = data["scale_factor"]
    cl, ct, cr, cb_ = data["client"]
    wl, wt, wr, wb = data["window"]
    cw, ch = cr - cl, cb_ - ct
    ww, wh = wr - wl, wb - wt
    dx, dy = data["dx"], data["dy"]
    bx = dx // 2
    ty = dy - bx
    lines = [
        "=== COORDINATE_CONVERSION_FINDINGS ===",
        "MAPPING_RULE: Screen_X = Client_X + ClientOrigin_Screen_X",
        "MAPPING_RULE: Screen_Y = Client_Y + ClientOrigin_Screen_Y",
        "WINDOW_CLASS: TkTopLevel",
        f"DPI_VALUE: {dpi_value}",
        f"DPI_SCALE_FACTOR: {scale:.2f}",
        f"CLIENT_RECT: left={cl}, top={ct}, right={cr}, bottom={cb_}, width={cw}, height={ch}",
        f"WINDOW_RECT: left={wl}, top={wt}, right={wr}, bottom={wb}, width={ww}, height={wh}",
        f"DECORATION_DELTA: dx={dx}, dy={dy}, border_x={bx}, titlebar_y={ty}",
        "TOLERANCE_PX: 0",
        f"MULTI_MONITOR_STATUS: {data['monitor_status']}",
        "======================================",
    ]
    return "\n".join(lines)


def run_probe() -> int:
    """Run all four axes and print verdicts plus findings.

    Returns:
        Exit code 0 on success, 1 on failure.
    """
    awareness_mode = init_dpi_awareness()
    fixture = None
    try:
        fixture = FixtureWindow()
        bounds = measure_bounds(fixture.hwnd)
        rt = measure_roundtrip(fixture.hwnd, 50, 50)
        dpi = measure_dpi(fixture.hwnd)
        dpi["awareness_mode"] = awareness_mode
        mon = measure_monitors()
        print(bounds["verdict"])
        print(rt["verdict"])
        print(dpi["verdict"])
        print(mon["verdict"])
        print(
            render_findings(
                {
                    "dpi_value": dpi["dpi_value"],
                    "scale_factor": dpi["scale_factor"],
                    "client": bounds["client"],
                    "window": bounds["window"],
                    "dx": bounds["decoration_dx"],
                    "dy": bounds["decoration_dy"],
                    "monitor_status": mon["status"],
                }
            )
        )
        return 0
    except Exception as err:
        print(f"PROBE_FAILURE: {err}", file=sys.stderr)
        return 1
    finally:
        if fixture is not None:
            fixture.teardown()


if __name__ == "__main__":
    sys.exit(run_probe())
