"""Window test scaffold fixtures (Phase 3 Sprint 1 Task 7).

Pure data factories emitting typed dictionary shapes mirroring the Phase 3
Domain Model entity tables. No platform imports, no OS calls.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import TypedDict

from taketurn.artifacts import StorageManager
from taketurn.models import SESSION_ID_HEX_LEN, SESSION_ID_PREFIX, SessionId
from tests.fixtures.manual_clock import ManualClock

__all__ = [
    "BoundsDict",
    "DecorationDeltaDict",
    "FakeTopology",
    "ManualClock",
    "MonitorInfoDict",
    "SizeDict",
    "WindowInfoDict",
    "WindowSelectorDict",
    "create_temp_storage_manager",
    "make_bounds_dict",
    "make_decoration_delta_dict",
    "make_fake_topology",
    "make_monitor_info_dict",
    "make_session_id",
    "make_window_info_dict",
    "make_window_selector_dict",
]


class SizeDict(TypedDict):
    """Client area size in pixels."""

    width: int
    height: int


class BoundsDict(TypedDict):
    """Rectangle tagged with a coordinate space."""

    x: int
    y: int
    width: int
    height: int
    space: str


class WindowInfoDict(TypedDict):
    """Pure data shape for WindowInfo."""

    handle: str
    process_id: int
    process_name: str | None
    title: str | None
    client_size: SizeDict
    is_visible: bool
    is_minimized: bool


class MonitorInfoDict(TypedDict):
    """Pure data shape for MonitorInfo."""

    monitor_id: str
    bounds: BoundsDict
    dpi_scale: float
    is_primary: bool


class DecorationDeltaDict(TypedDict):
    """Pure data shape for DecorationDelta."""

    dx: int
    dy: int
    border_x: int
    titlebar_y: int
    derived_at_ms: int


class WindowSelectorDict(TypedDict):
    """Pure data shape for WindowSelector."""

    process_id: int | None
    handle: str | None
    title_contains: str | None
    process_name: str | None


class FakeTopology(TypedDict):
    """Aggregate topology of windows and monitors."""

    windows: list[WindowInfoDict]
    monitors: list[MonitorInfoDict]


def make_bounds_dict(
    x: int = 0, y: int = 0, width: int = 800, height: int = 600, space: str = "CLIENT"
) -> BoundsDict:
    """Build a BoundsDict tagged with coordinate space.

    Args:
        x: Left origin in pixels.
        y: Top origin in pixels.
        width: Extent width; must be positive.
        height: Extent height; must be positive.
        space: One of CLIENT, WINDOW, or SCREEN.

    Returns:
        BoundsDict with the given geometry and space tag.

    Raises:
        ValueError: If extents are non-positive or space is unknown.
    """
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    if space not in ("CLIENT", "WINDOW", "SCREEN"):
        raise ValueError("space must be CLIENT, WINDOW, or SCREEN")
    return BoundsDict(x=x, y=y, width=width, height=height, space=space)


def make_window_info_dict(
    handle: str = "1001",
    process_id: int = 1234,
    process_name: str | None = "test_app.exe",
    title: str | None = "Test Window",
    client_size: SizeDict | None = None,
    is_visible: bool = True,
    is_minimized: bool = False,
) -> WindowInfoDict:
    """Build a WindowInfoDict with realistic defaults.

    Args:
        handle: Window handle string.
        process_id: Owning process id.
        process_name: Owning process name or None.
        title: Window title or None.
        client_size: Client size; defaults to 800x600 when None.
        is_visible: Visibility flag.
        is_minimized: Minimized flag.

    Returns:
        WindowInfoDict with the given fields.
    """
    effective: SizeDict = (
        client_size if client_size is not None else SizeDict(width=800, height=600)
    )
    return WindowInfoDict(
        handle=handle,
        process_id=process_id,
        process_name=process_name,
        title=title,
        client_size=effective,
        is_visible=is_visible,
        is_minimized=is_minimized,
    )


def make_monitor_info_dict(
    monitor_id: str = "mon_0",
    bounds: BoundsDict | None = None,
    dpi_scale: float = 1.0,
    is_primary: bool = True,
) -> MonitorInfoDict:
    """Build a MonitorInfoDict.

    Args:
        monitor_id: Monitor identifier.
        bounds: SCREEN-space bounds; defaults to 1920x1080 at origin.
        dpi_scale: DPI scale factor.
        is_primary: Whether this is the primary monitor.

    Returns:
        MonitorInfoDict with the given fields.
    """
    effective = (
        bounds
        if bounds is not None
        else make_bounds_dict(x=0, y=0, width=1920, height=1080, space="SCREEN")
    )
    return MonitorInfoDict(
        monitor_id=monitor_id,
        bounds=effective,
        dpi_scale=dpi_scale,
        is_primary=is_primary,
    )


def make_decoration_delta_dict(
    dx: int = 22,
    dy: int = 56,
    border_x: int = 11,
    titlebar_y: int = 45,
    derived_at_ms: int = 1000,
) -> DecorationDeltaDict:
    """Build a DecorationDeltaDict.

    Args:
        dx: Horizontal decoration delta.
        dy: Vertical decoration delta.
        border_x: Border width.
        titlebar_y: Titlebar height.
        derived_at_ms: Derivation timestamp in ms.

    Returns:
        DecorationDeltaDict with the given chrome dimensions.
    """
    return DecorationDeltaDict(
        dx=dx,
        dy=dy,
        border_x=border_x,
        titlebar_y=titlebar_y,
        derived_at_ms=derived_at_ms,
    )


def make_window_selector_dict(
    process_id: int | None = None,
    handle: str | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
) -> WindowSelectorDict:
    """Build a WindowSelectorDict.

    Args:
        process_id: Process id criterion or None.
        handle: Handle criterion or None.
        title_contains: Title substring criterion or None.
        process_name: Process name criterion or None.

    Returns:
        WindowSelectorDict with the given criteria.

    Raises:
        ValueError: If all criteria are None.
    """
    if process_id is None and handle is None and title_contains is None and process_name is None:
        raise ValueError("at least one selector criterion must be provided")
    return WindowSelectorDict(
        process_id=process_id,
        handle=handle,
        title_contains=title_contains,
        process_name=process_name,
    )


def make_fake_topology(
    window_count: int = 1,
    monitor_count: int = 1,
    base_pid: int = 1000,
    base_handle: int = 1001,
    dpi_scales: list[float] | None = None,
) -> FakeTopology:
    """Build a parameterizable fake window/monitor topology.

    Args:
        window_count: Number of windows to generate.
        monitor_count: Number of monitors to generate.
        base_pid: Base process id; window j gets base_pid + j // 2.
        base_handle: Base handle; window j gets str(base_handle + j).
        dpi_scales: Per-monitor DPI scales; defaults to 1.0 each.

    Returns:
        FakeTopology with generated windows and monitors.
    """
    monitors: list[MonitorInfoDict] = []
    for i in range(monitor_count):
        scale = 1.0
        if dpi_scales is not None and i < len(dpi_scales):
            scale = dpi_scales[i]
        mon_bounds = make_bounds_dict(x=i * 1920, y=0, width=1920, height=1080, space="SCREEN")
        monitors.append(
            make_monitor_info_dict(
                monitor_id="mon_" + str(i),
                bounds=mon_bounds,
                dpi_scale=scale,
                is_primary=(i == 0),
            )
        )
    windows: list[WindowInfoDict] = []
    for j in range(window_count):
        windows.append(
            make_window_info_dict(
                handle=str(base_handle + j),
                process_id=base_pid + (j // 2),
                title="Window " + str(j + 1),
            )
        )
    return FakeTopology(windows=windows, monitors=monitors)


def make_session_id(hex_suffix: str | None = None) -> SessionId:
    """Generate a valid SessionId.

    Args:
        hex_suffix: 32-char hex suffix or None for a random uuid4 suffix.

    Returns:
        SessionId with the ses_ prefix.

    Raises:
        ValueError: If hex_suffix length is not 32.
    """
    if hex_suffix is None:
        suffix = uuid.uuid4().hex
    else:
        if len(hex_suffix) != SESSION_ID_HEX_LEN:
            raise ValueError("hex_suffix must be 32 characters")
        suffix = hex_suffix
    return SessionId(SESSION_ID_PREFIX + suffix)


def create_temp_storage_manager(root_path: Path) -> StorageManager:
    """Instantiate a StorageManager rooted at the given path.

    Args:
        root_path: Storage root directory.

    Returns:
        StorageManager initialized with root_path.
    """
    return StorageManager(root_path)
