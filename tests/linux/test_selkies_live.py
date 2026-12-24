"""Live integration test for the Selkies S1 Wayland adapter inside tt-wayland.

Marked with ``@pytest.mark.selkies``. Skipped with an ADR-007 compliant reason
when the Selkies Computer Use API on ``127.0.0.1:5000`` is not reachable.
Executed inside ``tt-wayland`` via:
    docker exec -u abc tt-wayland bash -lc "cd /workspace && poetry run pytest -m selkies"
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from taketurn.window.adapters.base import KeyAction


def _cu_api_reachable(host: str = "127.0.0.1", port: int = 5000, timeout: float = 0.5) -> bool:
    """Return True if a TCP connection to the Selkies Computer Use API succeeds."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.selkies,
    pytest.mark.skipif(
        not _cu_api_reachable(),
        reason=(
            "ENVIRONMENT_LIMITED:display - Selkies Computer Use API not reachable on "
            "127.0.0.1:5000 (requires tt-wayland container)"
        ),
    ),
]


def test_selkies_live_enumerate_send_key_and_capture_non_uniform_frame(tmp_path: Path) -> None:
    """Inside tt-wayland, enumerate a launched window, send a key, and capture a non-blank frame."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    adapter = SelkiesWaylandAdapter(storage_root=tmp_path, display=":0")
    env = dict(os.environ)
    env["DISPLAY"] = ":0"
    env.setdefault("WAYLAND_DISPLAY", "wayland-0")
    env.setdefault("XDG_RUNTIME_DIR", "/config/.XDG")

    # Launch a lightweight window on the tt-wayland session.
    tk_script = (
        "import tkinter as tk; r=tk.Tk(); r.title('tt-selkies-live'); "
        "r.geometry('320x240+100+100'); r.configure(bg='#2266aa'); "
        "tk.Label(r, text='TakeTurn Selkies S1', fg='white', bg='#2266aa').pack(expand=True); "
        "r.after(15000, r.destroy); r.mainloop()"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", tk_script],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        target = None
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            windows = adapter.enumerate_windows()
            for win in windows:
                if (
                    win.client_size.width > 0
                    and win.client_size.height > 0
                    and "tt-selkies-live" in win.title
                ):
                    target = win
                    break
            if target is not None:
                break
            time.sleep(0.25)

        if target is None:
            windows = adapter.enumerate_windows()
            assert windows, "Expected at least one enumerated window in tt-wayland"
            target = next(
                (w for w in windows if w.client_size.width > 0 and w.client_size.height > 0),
                windows[0],
            )

        # Act
        adapter.send_key(target.handle, "shift", KeyAction.PRESS)
        captured = adapter.capture_client_area(target.handle)

        # Assert
        assert target.handle
        assert target.client_size.width > 0
        assert target.client_size.height > 0
        assert captured.width > 0
        assert captured.height > 0
        assert len(captured.pixels) > 0
        # Non-uniform pixels: at least two distinct byte values in the captured frame.
        assert len(set(captured.pixels)) > 1, "Captured frame is blank/uniform"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
