"""Window adapter host selection (Phase 3 Sprint 1 Task 3).

Host identification with FR-6 backend detection: on linux with no explicit
platform override, selection consults the environment and probes the loopback
Computer Use API (bounded TCP connect) to choose between selkies-wayland and
x11. No import-time side effects.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Created select_adapter host selection.
# - Phase 3 Sprint 4 Task 7: win32 branch returns WindowsAdapter (linux keeps FakeWindowAdapter).
# - Phase 1 Sprint 1 Task TD-001: linux branch returns LinuxX11Adapter via lazy import.

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import cast

from taketurn.errors import CapabilityUnavailableError, TakeTurnError
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    BoundsPair,
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowPlatformAdapter,
)

__all__ = [
    "AdapterCapabilityProfile",
    "BoundsPair",
    "KeyAction",
    "PointerAction",
    "ScreenPoint",
    "WindowPlatformAdapter",
    "select_adapter",
]


def select_adapter(
    platform_override: str | None = None,
    env_override: Mapping[str, str] | None = None,
) -> type[WindowPlatformAdapter]:
    """Select the window adapter class from the host platform and environment.

    Args:
        platform_override: Host platform string override (defaults to sys.platform).
            An explicit "selkies-wayland" selects the Selkies adapter directly.
        env_override: Environment mapping consulted for FR-6 backend detection on
            linux when platform_override is None (e.g. PIXELFLUX_WAYLAND,
            WAYLAND_DISPLAY, DISPLAY). Detection performs a bounded loopback
            probe of the Computer Use API.

    Returns:
        The WindowsAdapter class for win32; the SelkiesWaylandAdapter class for
        selkies-wayland (explicit override or detected on linux); the
        LinuxX11Adapter class otherwise on linux.

    Raises:
        TakeTurnError: If the platform is unknown.
        CapabilityUnavailableError: If this is a Selkies Wayland desktop that cannot be reached.
    """
    host = platform_override if platform_override is not None else sys.platform
    if host == "win32":
        from taketurn.window.adapters.windows import WindowsAdapter

        return cast("type[WindowPlatformAdapter]", WindowsAdapter)
    if host == "selkies-wayland":
        from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

        return cast("type[WindowPlatformAdapter]", SelkiesWaylandAdapter)
    if host.startswith("linux"):
        if platform_override is None:
            from taketurn.window.detect import detect_backend, selkies_refusal

            detected = detect_backend(env=env_override, platform=host)
            if detected == "selkies-wayland":
                from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

                return cast("type[WindowPlatformAdapter]", SelkiesWaylandAdapter)
            refusal = selkies_refusal(env_override) if detected == "unknown" else None
            if refusal is not None:
                error = CapabilityUnavailableError(
                    "window_backend",
                    "linux",
                    "selkies-wayland",
                    "select_adapter",
                    "UNAVAILABLE",
                    f"{refusal}, but it cannot be reached. The X11 backend is not used instead, "
                    "because it does not check who receives the input",
                )
                error.recovery_hint = (
                    "Run 'taketurn doctor --json' as the desktop's own user to see what is missing."
                )
                raise error
        from taketurn.window.adapters.linux_x11 import LinuxX11Adapter

        return cast("type[WindowPlatformAdapter]", LinuxX11Adapter)
    raise TakeTurnError(f"Unsupported platform '{host}'")
