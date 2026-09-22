"""Shared interactive-desktop gating helper for tests/gui (Sprint 4 Task 7)."""

from __future__ import annotations

import importlib
import sys

import pytest


def _require_windows_interactive_desktop() -> None:
    """Skip unless on an interactive Windows desktop (WinSta0)."""
    if sys.platform != "win32":
        pytest.skip(
            "ENVIRONMENT_LIMITED: non-Windows host; interactive WinSta0 desktop unavailable "
            f"(sys.platform={sys.platform!r})"
        )
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetDesktopWindow()
    except Exception as exc:
        pytest.skip(f"ENVIRONMENT_LIMITED: WinSta0 desktop probe failed: {exc}")
        return
    if not hwnd:
        pytest.skip(
            "ENVIRONMENT_LIMITED: no WinSta0 interactive desktop (GetDesktopWindow returned 0)"
        )
    try:
        tkinter = importlib.import_module("tkinter")
        root = tkinter.Tk()
        root.withdraw()
        root.update()
        root.destroy()
    except Exception as exc:
        pytest.skip(f"ENVIRONMENT_LIMITED: tkinter init probe failed on WinSta0 desktop: {exc}")
