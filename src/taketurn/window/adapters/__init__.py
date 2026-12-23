"""Window adapter host selection (Phase 3 Sprint 1 Task 3).

Pure host identification; no platform calls, no probing, no import-time side effects.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Created select_adapter host selection.
# - Phase 3 Sprint 4 Task 7: win32 branch returns WindowsAdapter (linux keeps FakeWindowAdapter).
# - Phase 1 Sprint 1 Task TD-001: linux branch returns LinuxX11Adapter via lazy import.

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import cast

from taketurn.errors import TakeTurnError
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
    """Select the window adapter class by pure host identification.

    Args:
        platform_override: Host platform string override (defaults to sys.platform).
        env_override: Accepted for API stability but not consulted; selection is
            pure host identification.

    Returns:
        The WindowsAdapter class for win32; the LinuxX11Adapter class for linux.

    Raises:
        TakeTurnError: If the platform is unknown.
    """
    host = platform_override if platform_override is not None else sys.platform
    if host == "win32":
        from taketurn.window.adapters.windows import WindowsAdapter

        return cast("type[WindowPlatformAdapter]", WindowsAdapter)
    if host == "selkies-wayland":
        from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

        return cast("type[WindowPlatformAdapter]", SelkiesWaylandAdapter)
    if host.startswith("linux"):
        from taketurn.window.adapters.linux_x11 import LinuxX11Adapter

        return cast("type[WindowPlatformAdapter]", LinuxX11Adapter)
    raise TakeTurnError(f"Unsupported platform '{host}'")