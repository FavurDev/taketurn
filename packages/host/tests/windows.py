"""TakeTurn's own window in tests: its trial build, which a test can also ask to run something in the page."""

import contextlib
import json
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from taketurn_host import system, webview

TRIAL = Path(webview.__file__).parents[2] / "native" / webview.SOURCE / "out" / "trial"
HERE = (TRIAL / webview.PROGRAM).is_file()
OWN = bool(os.environ.get("TEST_OWN")) or system.OWN  # with TEST_OWN=1 a Linux plays as a Mac does: the window itself takes pictures and keys
HOSTED = HERE and (system.WINDOWS or OWN or bool(os.environ.get("DISPLAY")))  # the host finds no window on Wayland alone. The program runs there
RUNTIMES = [pytest.param("chrome", marks=pytest.mark.skipif(system.OWN or not system.find_chrome(), reason="no Chrome, or a Mac, where nobody plays in it")),
            pytest.param("webview", marks=pytest.mark.skipif(not HOSTED, reason="no trial build of TakeTurn's own window: native/README.md"))]
ASIDE = {"front": False, "x": -6000, "y": 100}  # beside every screen, and it takes no focus


def trial(monkeypatch) -> None:
    system.see_real_pixels()  # as the host does when it starts
    monkeypatch.setattr(webview, "PLACES", (TRIAL,))
    monkeypatch.setattr(webview.WebView, "extra", ASIDE)
    monkeypatch.setattr(system, "OWN", OWN)


def front() -> int:
    """The window that gets the keys now. A test takes them from nobody."""
    return system._user().GetForegroundWindow() if system.WINDOWS else 0


def press(window, name: str) -> None:
    """A button of our bar. On Windows by the message that a key gives it, and no key of the computer."""
    if not system.WINDOWS:
        return window.tell("press", name=name)
    part = next(one for one in window.bar()["parts"] if one["text"] == name and one["shown"])
    click = 0x00F5
    assert system._user().PostMessageW(part["handle"], click, 0, 0)


def key(window, code: int) -> None:
    """A key for whichever part of our bar has the focus there. It goes to that part alone."""
    if system.WINDOWS:
        handle = next(one["handle"] for one in window.bar()["parts"] if one["focus"])
        for message in (0x0100, 0x0101):
            system._user().PostMessageW(handle, message, code, 0)
    else:
        end = time.monotonic() + 10
        while not window.bar()["painted"] and time.monotonic() < end:  # a browser drops every key before it has shown the page once
            time.sleep(0.05)
        window.tell("key", code=code)
    time.sleep(0.1)


def cross(surface) -> None:
    """The cross on the window."""
    if system.WINDOWS:
        system._user().PostMessageW(int(surface.handle), 0x0010, 0, 0)
    elif system.MAC or not surface.handle:
        surface.helper.ask("cross")
    else:
        import ctypes

        from taketurn.window.adapters.linux_x11 import _load_x11

        class Message(ctypes.Structure):
            _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("sent", ctypes.c_int), ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                        ("kind", ctypes.c_ulong), ("format", ctypes.c_int), ("data", ctypes.c_long * 5), ("rest", ctypes.c_long * 12)]

        x11, client, bits = _load_x11(), 33, 32
        x11.XInternAtom.argtypes, x11.XInternAtom.restype = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int], ctypes.c_ulong
        screen, window = x11.XOpenDisplay(None), int(surface.handle)
        protocols, delete = (x11.XInternAtom(screen, name, False) for name in (b"WM_PROTOCOLS", b"WM_DELETE_WINDOW"))
        message = Message(client, 0, 1, screen, window, protocols, bits, (ctypes.c_long * 5)(delete, 0, 0, 0, 0))
        send = ctypes.CDLL("libX11.so.6").XSendEvent
        send.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        assert send(screen, window, False, 0, ctypes.byref(message))
        x11.XCloseDisplay(screen)


def end(pid: int) -> None:
    """End one program the hard way."""
    if system.WINDOWS:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=True)
    else:
        os.kill(pid, signal.SIGKILL)


def ended(pid: int) -> bool:
    """On Linux and macOS a program that ended keeps its number until whoever started it asks."""
    if system.MAC:
        return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] in ("", "Z")
    try:
        return not system.WINDOWS and Path(f"/proc/{pid}/stat").read_text().rpartition(") ")[2].startswith("Z")
    except OSError:
        return True


def listening(pids: set[int]) -> list:
    """The TCP ports on which one of these programs listens."""
    if system.WINDOWS:
        found = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, check=True).stdout
        return [one for one in found.splitlines() if "LISTENING" in one and one.split()[-1] in {str(pid) for pid in pids}]
    if system.MAC:
        found = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", ",".join(map(str, pids)), "-iTCP", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
        return found.splitlines()[1:]
    rows = [row.split() for name in ("tcp", "tcp6") for row in Path(f"/proc/net/{name}").read_text().splitlines()[1:]]
    there, sockets = {f"socket:[{row[9]}]": row[1] for row in rows if row[3] == "0A"}, set()
    for pid in pids:
        for one in Path(f"/proc/{pid}/fd").glob("*") if os.access(f"/proc/{pid}/fd", os.R_OK) else ():
            with contextlib.suppress(FileNotFoundError, ProcessLookupError):  # closed or ended since we asked for the list
                sockets.add(os.readlink(one))
    return [port for socket, port in there.items() if socket in sockets]


def tools(eyes, method: str, session: str, **params) -> dict:
    """Say one thing to the browser's DevTools, as the player or the page of a test."""
    if hasattr(eyes, "ask"):
        return eyes.ask(method, session, **params)
    return eyes.helper.ask("devtools", method=method, session=session, params=json.dumps(params))["result"]
