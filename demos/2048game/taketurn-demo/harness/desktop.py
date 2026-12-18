"""Interactive desktop gate for live GUI harness tests (ADR-007).

Reimplements the interactive-desktop check using stdlib + pytest only,
without importing ``tests/gui/_require_desktop.py``. Every skip uses the
closed ADR-007 vocabulary reason ``no_interactive_desktop``.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

import pytest

SKIP_REASON_NO_INTERACTIVE_DESKTOP = "no_interactive_desktop"


def require_interactive_desktop() -> None:
    """Skip the current test unless an interactive desktop is available.

    Uses the ADR-007 closed-vocabulary skip reason ``no_interactive_desktop``:
    - On Windows (``win32``): loads ``user32`` via ``ctypes.WinDLL`` with
      explicit ``GetDesktopWindow`` prototypes and skips if it returns 0 or raises.
    - On Linux (``linux*``): requires non-empty ``DISPLAY`` or ``WAYLAND_DISPLAY``.
    - On any other platform: skips unconditionally.
    """
    if sys.platform == "win32":
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
            user32.GetDesktopWindow.argtypes = []
            user32.GetDesktopWindow.restype = wintypes.HWND
            hwnd = user32.GetDesktopWindow()
        except (AttributeError, OSError):
            pytest.skip(SKIP_REASON_NO_INTERACTIVE_DESKTOP)
            return
        if not hwnd:
            pytest.skip(SKIP_REASON_NO_INTERACTIVE_DESKTOP)
        return
    if sys.platform.startswith("linux"):
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            return
        pytest.skip(SKIP_REASON_NO_INTERACTIVE_DESKTOP)
        return
    pytest.skip(SKIP_REASON_NO_INTERACTIVE_DESKTOP)
