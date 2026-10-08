"""Shared interactive-desktop gating helper for tests/gui (Sprint 4 Task 7)."""

from __future__ import annotations

import importlib
import sys

import pytest


def _require_windows_interactive_desktop() -> None:
    """Skip unless on an interactive Windows desktop (WinSta0)."""
    if sys.platform != "win32":
        pytest.skip(
            "ENVIRONMENT_LIMITED:platform - Windows platform required for interactive desktop tests"
        )
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetDesktopWindow()
    except Exception:
        pytest.skip("ENVIRONMENT_LIMITED:display - interactive desktop session required")
        return
    if not hwnd:
        pytest.skip("ENVIRONMENT_LIMITED:display - interactive desktop session required")
    try:
        tkinter = importlib.import_module("tkinter")
        root = tkinter.Tk()
        root.withdraw()
        root.update()
        root.destroy()
    except Exception:
        pytest.skip("ENVIRONMENT_LIMITED:display - interactive desktop session required")
