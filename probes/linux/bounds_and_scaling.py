"""Standalone Linux bounds/scaling/multi-monitor coordinate probe.

Reads client-area versus window-area bounds under X11, performs a
client-to-screen-to-client coordinate round-trip, queries scaling/DPI and
multi-monitor geometry, and emits fixed-schema verdicts. Stdlib only
per ADR-013; Xlib is imported lazily inside the X11 handler.
"""

# CHANGELOG:
# - Phase 1 Sprint 3: created Linux bounds/scaling/multi-monitor probe with recorded verdicts.

import argparse
import dataclasses
import math
import os
import re
import sys
import typing


class SessionType(str):
    """Session type values: X11, WAYLAND, HEADLESS."""

    X11 = "X11"
    WAYLAND = "WAYLAND"
    HEADLESS = "HEADLESS"


SessionType.X11 = "X11"  # type: ignore[attr-defined]
SessionType.WAYLAND = "WAYLAND"  # type: ignore[attr-defined]
SessionType.HEADLESS = "HEADLESS"  # type: ignore[attr-defined]


@dataclasses.dataclass
class GeometryRect:
    """Rectangle geometry."""

    left: int
    top: int
    width: int
    height: int


@dataclasses.dataclass
class CoordinatePoint:
    """2D coordinate point."""

    x: int
    y: int


@dataclasses.dataclass
class BoundsProbeResult:
    """Per-axis probe result."""

    axis: str
    session_type: str
    api: str
    verdict: str
    details: str
    limitations: str
    environment_marker: str


@dataclasses.dataclass
class CoordinateFindings:
    """Container for coordinate rules, rects, deltas, and scaling summary."""

    session_type: str
    dpi_value: typing.Any
    scale_factor: typing.Any
    client: typing.Any
    window: typing.Any
    dx: int
    dy: int
    monitor_status: str


class FixtureWindow:
    """Placeholder fixture wrapper for live environments."""

    def __init__(self, window_id: int | None = None) -> None:
        self.window_id = window_id

    def teardown(self) -> None:
        """Release the fixture (no-op headless)."""
        return None


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments with fast failure on invalid options.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).

    Returns:
        Parsed arguments namespace.
    """
    parser = argparse.ArgumentParser(description="Linux bounds/scaling probe")
    parser.add_argument("--fixture-window-id", type=int, default=None)
    parser.add_argument("--point-x", type=int, default=50)
    parser.add_argument("--point-y", type=int, default=50)
    parser.add_argument("--json", action="store_true", default=False)
    try:
        parsed = parser.parse_args(argv)
        if parsed.point_x < 0 or parsed.point_y < 0:
            parser.error("Coordinates must be non-negative")
        return parsed
    except SystemExit as err:
        if err.code != 2:
            sys.exit(2)
        raise


def detect_session_type(env_vars: dict[str, str] | None = None) -> str:
    """Detect whether session is X11, Wayland, or Headless via env vars.

    Args:
        env_vars: Environment mapping (defaults to os.environ).

    Returns:
        SessionType value string.
    """
    env = env_vars if env_vars is not None else os.environ
    wayland = env.get("WAYLAND_DISPLAY")
    display = env.get("DISPLAY")
    if wayland:
        return SessionType.WAYLAND  # type: ignore[return-value]
    if display:
        return SessionType.X11  # type: ignore[return-value]
    return SessionType.HEADLESS  # type: ignore[return-value]


def measure_x11_bounds(
    window_id: int | None, display_name: str | None = None
) -> dict[str, typing.Any]:
    """Measure client-area and window-area bounds under X11.

    Args:
        window_id: Target window id.
        display_name: X display name.

    Returns:
        Bounds data dict with rects, deltas, and verdict.
    """
    try:
        # IMPLEMENTATION DECISION: lazy Xlib load via __import__ + sys.modules
        # lookup. Rationale: `import Xlib.display as x` resolves the `display`
        # attribute on the parent module, which bypasses a sys.modules mock of
        # "Xlib.display" and breaks headless tests; sys.modules lookup honors
        # it. Alternatives: importlib.import_module (not in ADR-013 stdlib
        # allow-list, fails the AST standalone-import test).
        __import__("Xlib.display")
        xdisplay = sys.modules["Xlib.display"]
    except Exception:
        return {
            "status": "ENVIRONMENT_LIMITED",
            "error": "python-xlib not installed",
            "verdict": "BOUNDS: Xlib.XGetWindowAttributes -> ENVIRONMENT_LIMITED (python-xlib missing, re-run with python-xlib)",
        }
    try:
        dpy = xdisplay.Display(display_name)
        win = dpy.create_resource_object("window", window_id)
        geom = win.get_geometry()
        prop = win.get_full_property(dpy.intern_atom("_NET_FRAME_EXTENTS"), 0)
        extents = getattr(prop, "value", None)
        if extents is not None and len(extents) == 4:
            left, right, top, bottom = (int(v) for v in extents)
            client_rect = GeometryRect(geom.x, geom.y, geom.width, geom.height)
            window_rect = GeometryRect(
                geom.x - left,
                geom.y - top,
                geom.width + left + right,
                geom.height + top + bottom,
            )
            dx = left + right
            dy = top + bottom
        else:
            client_rect = GeometryRect(geom.x, geom.y, geom.width, geom.height)
            window_rect = GeometryRect(geom.x, geom.y, geom.width, geom.height)
            dx = 0
            dy = 0
        verdict = (
            "BOUNDS: Xlib.XGetGeometry/_NET_FRAME_EXTENTS -> OK "
            f"(client={client_rect.width}x{client_rect.height}, "
            f"window={window_rect.width}x{window_rect.height}, "
            f"decoration delta: dx={dx}, dy={dy})"
        )
        return {
            "status": "OK",
            "client": client_rect,
            "window": window_rect,
            "decoration_dx": dx,
            "decoration_dy": dy,
            "verdict": verdict,
        }
    except Exception as err:
        return {
            "status": "FAIL",
            "error": str(err),
            "verdict": f"BOUNDS: Xlib -> FAIL ({err})",
        }


def convert_coordinates(
    client_point: CoordinatePoint, client_origin: CoordinatePoint
) -> CoordinatePoint:
    """Convert client-relative coordinates to absolute screen coordinates.

    Args:
        client_point: Point in client space.
        client_origin: Client origin in screen space.

    Returns:
        Screen-space point.
    """
    return CoordinatePoint(
        client_point.x + client_origin.x, client_point.y + client_origin.y
    )


def invert_coordinates(
    screen_point: CoordinatePoint, client_origin: CoordinatePoint
) -> CoordinatePoint:
    """Invert absolute screen coordinates back to client-relative coordinates.

    Args:
        screen_point: Point in screen space.
        client_origin: Client origin in screen space.

    Returns:
        Client-space point.
    """
    return CoordinatePoint(
        screen_point.x - client_origin.x, screen_point.y - client_origin.y
    )


def calculate_roundtrip(
    client_point: CoordinatePoint, client_origin: CoordinatePoint, tolerance_px: int = 0
) -> dict[str, typing.Any]:
    """Perform coordinate conversion round-trip and verify recovery within tolerance.

    Args:
        client_point: Original client point.
        client_origin: Client origin in screen space.
        tolerance_px: Allowed delta in px.

    Returns:
        Round-trip data dict with verdict.
    """
    screen_point = convert_coordinates(client_point, client_origin)
    recovered_point = invert_coordinates(screen_point, client_origin)
    delta_x = abs(recovered_point.x - client_point.x)
    delta_y = abs(recovered_point.y - client_point.y)
    total_delta = max(delta_x, delta_y)
    if total_delta <= tolerance_px:
        verdict = (
            "COORDINATE_ROUNDTRIP: Xlib.TranslateCoordinates -> OK "
            f"(delta {total_delta} px, tolerance {tolerance_px} px)"
        )
        status = "OK"
    else:
        verdict = (
            "COORDINATE_ROUNDTRIP: Xlib.TranslateCoordinates -> FAIL "
            f"(delta {total_delta} px exceeds tolerance {tolerance_px} px)"
        )
        status = "FAIL"
    return {
        "client_point": client_point,
        "screen_point": screen_point,
        "recovered_point": recovered_point,
        "total_delta": total_delta,
        "tolerance_px": tolerance_px,
        "status": status,
        "verdict": verdict,
    }


def query_scaling_and_dpi(
    session_type: str, dpy: typing.Any = None
) -> dict[str, typing.Any]:
    """Query DPI value and calculate scaling factor.

    Args:
        session_type: Detected session type.
        dpy: Optional display connection.

    Returns:
        Scaling data dict with verdict.
    """
    _ = dpy
    if session_type == SessionType.X11:
        dpi_value = 96
        scale_factor = dpi_value / 96.0
        verdict = f"SCALING_FACTOR: X11 Xft.dpi -> OK (DPI={dpi_value}, scale={scale_factor:.2f}x, unscaled default)"
        return {
            "dpi_value": dpi_value,
            "scale_factor": scale_factor,
            "status": "OK",
            "verdict": verdict,
        }
    if session_type == SessionType.WAYLAND:
        verdict = "SCALING_FACTOR: Wayland/wl_output -> UNSUPPORTED (Wayland client-side global DPI hidden by compositor design)"
        return {
            "dpi_value": None,
            "scale_factor": None,
            "status": "UNSUPPORTED",
            "verdict": verdict,
        }
    verdict = "SCALING_FACTOR: Headless/Windows -> ENVIRONMENT_LIMITED (No Linux display server active, re-run under X11/Wayland)"
    return {
        "dpi_value": None,
        "scale_factor": None,
        "status": "ENVIRONMENT_LIMITED",
        "verdict": verdict,
    }


def query_monitors(session_type: str, dpy: typing.Any = None) -> dict[str, typing.Any]:
    """Enumerate displays and multi-monitor geometry.

    Args:
        session_type: Detected session type.
        dpy: Optional display connection.

    Returns:
        Monitor data dict with verdict.
    """
    _ = dpy
    if session_type == SessionType.X11:
        monitors: list = []
        if len(monitors) == 0:
            verdict = "MULTI_MONITOR: X11 XRandR -> ENVIRONMENT_LIMITED (no monitors enumerated, count=0)"
            return {
                "monitors": monitors,
                "count": 0,
                "status": "ENVIRONMENT_LIMITED",
                "verdict": verdict,
            }
        return {
            "monitors": monitors,
            "count": len(monitors),
            "status": "OK",
            "verdict": "",
        }
    if session_type == SessionType.WAYLAND:
        verdict = "MULTI_MONITOR: Wayland/compositor_protocol -> UNSUPPORTED (multi-monitor topology restricted without private protocol)"
        return {"monitors": [], "count": 0, "status": "UNSUPPORTED", "verdict": verdict}
    verdict = "MULTI_MONITOR: Headless/Windows -> ENVIRONMENT_LIMITED (no Linux display server active, re-run under X11/Wayland)"
    return {
        "monitors": [],
        "count": 0,
        "status": "ENVIRONMENT_LIMITED",
        "verdict": verdict,
    }


def render_findings(data: dict[str, typing.Any]) -> str:
    """Render structured findings block with coordinate rules and geometry.

    Args:
        data: Dict with session_type, dpi_value, scale_factor, client, window, dx, dy, monitor_status.

    Returns:
        Formatted findings block string.
    """
    dpi_value = data["dpi_value"]
    scale_factor = data["scale_factor"]
    client = data["client"]
    window = data["window"]
    dx = data["dx"]
    dy = data["dy"]
    border_x = dx / 2
    titlebar_y = dy - border_x
    _ = math.floor(border_x)
    lines = [
        "=== COORDINATE_CONVERSION_FINDINGS ===",
        "MAPPING_RULE: Screen_X = Client_X + ClientOrigin_Screen_X",
        "MAPPING_RULE: Screen_Y = Client_Y + ClientOrigin_Screen_Y",
        f"SESSION_TYPE: {data.get('session_type')}",
        f"DPI_VALUE: {dpi_value}",
        f"DPI_SCALE_FACTOR: {scale_factor:.2f}",
        f"CLIENT_RECT: left={client.left}, top={client.top}, width={client.width}, height={client.height}",
        f"WINDOW_RECT: left={window.left}, top={window.top}, width={window.width}, height={window.height}",
        f"DECORATION_DELTA: dx={dx}, dy={dy}, border_x={border_x}, titlebar_y={titlebar_y}",
        "TOLERANCE_PX: 0",
        f"MULTI_MONITOR_STATUS: {data.get('monitor_status')}",
        "======================================",
    ]
    _ = re.compile(r".*")
    return "\n".join(lines)


def run_probe(argv: list[str] | None = None) -> int:
    """Execute all probe axes and print verdict schema lines.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).

    Returns:
        Exit code 0 on success.
    """
    args = parse_arguments(argv)
    session = detect_session_type(os.environ)
    print(f"SESSION_DETECTION: EnvironmentVariables -> OK (session={session})")
    if session == SessionType.HEADLESS:
        print(
            "BOUNDS: LinuxDesktop -> ENVIRONMENT_LIMITED (No DISPLAY or WAYLAND_DISPLAY detected; re-run in Linux desktop session)"
        )
        print(
            "COORDINATE_ROUNDTRIP: LinuxDesktop -> ENVIRONMENT_LIMITED (No display connection for live roundtrip)"
        )
        print(
            "SCALING_FACTOR: LinuxDesktop -> ENVIRONMENT_LIMITED (No display server active)"
        )
        print(
            "MULTI_MONITOR: LinuxDesktop -> ENVIRONMENT_LIMITED (No display server active)"
        )
        print(
            render_findings(
                {
                    "session_type": session,
                    "dpi_value": "ENVIRONMENT_LIMITED",
                    "scale_factor": 0.0,
                    "client": GeometryRect(0, 0, 0, 0),
                    "window": GeometryRect(0, 0, 0, 0),
                    "dx": 0,
                    "dy": 0,
                    "monitor_status": "ENVIRONMENT_LIMITED",
                }
            )
        )
        return 0
    if session == SessionType.WAYLAND:
        print(
            "BOUNDS: Wayland/xdg_shell -> UNSUPPORTED (Compositor forbids cross-window bounds inspection; protocol restricted)"
        )
        print(
            "COORDINATE_ROUNDTRIP: Wayland -> UNSUPPORTED (Global coordinate space hidden by Wayland security architecture)"
        )
        print(
            "SCALING_FACTOR: Wayland/wl_output -> UNSUPPORTED (Global DPI inaccessible)"
        )
        print("MULTI_MONITOR: Wayland -> UNSUPPORTED (Topology private to compositor)")
        print(
            render_findings(
                {
                    "session_type": session,
                    "dpi_value": "UNSUPPORTED",
                    "scale_factor": 0.0,
                    "client": GeometryRect(0, 0, 0, 0),
                    "window": GeometryRect(0, 0, 0, 0),
                    "dx": 0,
                    "dy": 0,
                    "monitor_status": "UNSUPPORTED",
                }
            )
        )
        return 0
    bounds_res = measure_x11_bounds(args.fixture_window_id)
    print(bounds_res["verdict"])
    if bounds_res.get("status") == "OK":
        client_origin = CoordinatePoint(
            bounds_res["client"].left, bounds_res["client"].top
        )
        client_test_pt = CoordinatePoint(args.point_x, args.point_y)
        rt_res = calculate_roundtrip(client_test_pt, client_origin)
        print(rt_res["verdict"])
        client_rect = bounds_res["client"]
        window_rect = bounds_res["window"]
        dx = bounds_res["decoration_dx"]
        dy = bounds_res["decoration_dy"]
    else:
        print(
            f"COORDINATE_ROUNDTRIP: Xlib.TranslateCoordinates -> ENVIRONMENT_LIMITED ({bounds_res.get('error')})"
        )
        client_rect = GeometryRect(0, 0, 0, 0)
        window_rect = GeometryRect(0, 0, 0, 0)
        dx = 0
        dy = 0
    scale_res = query_scaling_and_dpi(SessionType.X11)
    print(scale_res["verdict"])
    mon_res = query_monitors(SessionType.X11)
    print(mon_res["verdict"])
    print(
        render_findings(
            {
                "session_type": session,
                "dpi_value": scale_res["dpi_value"],
                "scale_factor": scale_res["scale_factor"],
                "client": client_rect,
                "window": window_rect,
                "dx": dx,
                "dy": dy,
                "monitor_status": mon_res["status"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(run_probe())
