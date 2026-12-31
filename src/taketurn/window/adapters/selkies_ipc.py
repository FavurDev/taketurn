"""Asks the compositor of the Selkies desktop which windows there are, and which has the focus.

Selkies ships ``labwc`` with a small control socket, ``labwc.sock``, next to the Wayland socket.
It lists native Wayland windows too, which the X server cannot see. That makes it the one place
that knows what lies on top of what.

Stdlib only. Nothing connects at import time.
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONTROL_TIMEOUT_S: float = 5.0
CONTROL_SOCKET_NAME = "labwc.sock"
DEFAULT_RUNTIME_DIR = "/config/.XDG"
# Selkies from 2.3 on has no labwc. It opens one such socket for each of its displays.
DISPLAY_SOCKETS = "selkies-display-*"
CU_TOKEN = "SELKIES_COMPUTER_USE_TOKEN"
# Selkies writes its settings here for programs of the same user. Nobody else can read the file.
_SETTINGS_FILE = "selkies-session-env.json"
_LONGEST_ANSWER = 1000000
# What reading an answer raises when a socket broke, or sent something that makes no sense.
BROKEN_ANSWER = (OSError, struct.error, IndexError, OverflowError)


class DesktopControlError(OSError):
    """The control socket gave no usable answer."""


def open_local_socket(path: str, timeout_s: float) -> socket.socket:
    """Connect to a local socket. Only a system that has them can run a Selkies desktop."""
    if sys.platform == "win32":
        raise OSError("this system has no local sockets of the Linux kind")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout_s)
        sock.connect(path)
    except BaseException:
        sock.close()
        raise
    return sock


def desktop_settings(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the settings of the desktop: this process's own, and those that Selkies wrote down.

    What Selkies wrote down counts more, because the desktop runs with it.
    """
    found = dict(os.environ if env is None else env)
    runtime = found.get("XDG_RUNTIME_DIR", "").strip() or DEFAULT_RUNTIME_DIR
    for directory in dict.fromkeys((DEFAULT_RUNTIME_DIR, runtime)):
        try:
            text = (Path(directory) / _SETTINGS_FILE).read_text(encoding="utf-8")
            written = json.loads(text)
        except (OSError, ValueError):
            continue
        if isinstance(written, dict):
            found.update({k: v for k, v in written.items() if isinstance(v, str) and v})
    return found


@dataclass(frozen=True)
class DesktopWindow:
    """One window as the compositor lists it.

    ``xid`` is None when the compositor does not say which X window it is, and 0 when it is none,
    or nobody knows which. ``frame`` is all that the window covers, when that is more than its
    content. ``order`` tells which of two X windows was opened first.
    """

    pid: int
    x: int
    y: int
    width: int
    height: int
    title: str
    minimized: bool
    focused: bool
    xid: int | None = None
    frame: tuple[int, int, int, int] | None = None
    order: int | None = None

    def overlaps(self, x: int, y: int, width: int, height: int) -> bool:
        """Return True when the window covers any part of a rectangle."""
        left, top, wide, high = self.frame or (self.x, self.y, self.width, self.height)
        return left < x + width and x < left + wide and top < y + height and y < top + high


def _window(raw: object) -> DesktopWindow:
    if not isinstance(raw, dict):
        raise DesktopControlError("the desktop's control socket described a window in no known way")
    try:
        return DesktopWindow(
            pid=int(raw["pid"]),
            x=int(raw["x"]),
            y=int(raw["y"]),
            width=int(raw["width"]),
            height=int(raw["height"]),
            title=str(raw.get("title") or ""),
            minimized=bool(raw["minimized"]),
            focused=bool(raw["focused"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise DesktopControlError(
            f"the desktop's control socket left out part of a window: {exc}"
        ) from exc


class DesktopControl:
    """Client of ``labwc.sock``. Every question opens and closes its own connection."""

    def __init__(self, path: str, timeout_s: float = DEFAULT_CONTROL_TIMEOUT_S) -> None:
        self.path = path
        self._timeout_s = timeout_s

    def _ask(self, command: str) -> object:
        deadline = time.monotonic() + self._timeout_s
        answer = bytearray()
        with open_local_socket(self.path, self._timeout_s) as sock:
            sock.sendall(command.encode("ascii") + b"\n")
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("the desktop's control socket did not answer in time")
                sock.settimeout(left)
                chunk = sock.recv(65535)
                if not chunk:
                    break
                answer += chunk
                if len(answer) > _LONGEST_ANSWER:
                    raise DesktopControlError("the desktop's control socket sent too much")
        try:
            return json.loads(answer.decode("utf-8", "replace"))
        except ValueError as exc:
            raise DesktopControlError(
                f"the desktop's control socket gave no JSON for {command}: {exc}"
            ) from exc

    def windows(self) -> list[DesktopWindow]:
        """Return every window, the topmost first."""
        answer = self._ask("GET_WINDOWS")
        if answer is None:
            return []
        if not isinstance(answer, list):
            raise DesktopControlError("the desktop's control socket gave no list of windows")
        return [_window(raw) for raw in answer]

    def focused(self) -> DesktopWindow | None:
        """Return the window that has the keyboard, or None."""
        answer = self._ask("GET_FOCUSED_WINDOW")
        return None if answer is None else _window(answer)
