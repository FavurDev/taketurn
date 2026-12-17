"""Interactive desktop gate for live GUI harness tests (ADR-007).

Reimplements the interactive-desktop check using stdlib + pytest only,
without importing ``tests/gui/_require_desktop.py``. Every skip uses the
closed ADR-007 vocabulary reason ``no_interactive_desktop``.
"""

from __future__ import annotations

import ctypes
import sys

import pytest

SKIP_REASON_NO_INTERACTIVE_DESKTOP = "no_interactive_desktop"


def require_interactive_desktop() -> None:
    """Skip the current test unless an interactive Windows desktop is available.

    Uses the ADR-007 closed-vocabulary skip reason ``no_interactive_desktop``
    whenever the host is not Windows (``sys.platform != "win32"``) or the
    Win32 ``GetDesktopWindow`` call returns 0 or raises.
    """
    if sys.platform != "win32":
        pytest.skip(SKIP_REASON_NO_INTERACTIVE_DESKTOP)
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetDesktopWindow()
    except (AttributeError, OSError):
        pytest.skip(SKIP_REASON_NO_INTERACTIVE_DESKTOP)
        return
    if not hwnd:
        pytest.skip(SKIP_REASON_NO_INTERACTIVE_DESKTOP)
