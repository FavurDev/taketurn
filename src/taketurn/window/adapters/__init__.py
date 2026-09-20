"""Window adapter host selection (Phase 3 Sprint 1 Task 3).

Pure host identification; no platform calls, no probing, no import-time side effects.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Created select_adapter host selection.

from __future__ import annotations

import os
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
        env_override: Environment mapping override (defaults to os.environ).

    Returns:
        The FakeWindowAdapter class for win32 and all linux branches.

    Raises:
        TakeTurnError: If the platform is unknown.
    """
    host = platform_override if platform_override is not None else sys.platform
    env: Mapping[str, str] = env_override if env_override is not None else os.environ
    if host == "win32":
        from taketurn.window.adapters.fake import FakeWindowAdapter  # type: ignore[import-not-found]

        return cast("type[WindowPlatformAdapter]", FakeWindowAdapter)
    if host.startswith("linux"):
        _display = env.get("DISPLAY")
        _wayland = env.get("WAYLAND_DISPLAY")
        _ = (_display, _wayland)
        from taketurn.window.adapters.fake import FakeWindowAdapter

        return cast("type[WindowPlatformAdapter]", FakeWindowAdapter)
    raise TakeTurnError(f"Unsupported platform '{host}'")