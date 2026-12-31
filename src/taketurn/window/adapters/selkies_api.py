"""The parts of a Selkies desktop from version 2.3 on, which has no ``labwc``.

Selkies manages the windows there itself. Three things are different for TakeTurn:

- The list of windows comes over HTTP, from ``/api/pelorus/desktop``. It names no X window, so
  :func:`match_windows` finds out which X window each entry stands for.
- There is no virtual pointer. :class:`DesktopInput` moves and clicks through the Computer Use API,
  and types through the virtual keyboard as before.
- The list says that a new window is there about a fifth of a second before the screen shows it. So
  :func:`find_copy` compares each picture with the X server's own copies of the window.

Everything goes to this computer alone. A password or token never gets into an error text.

Stdlib only. Nothing connects at import time.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import stat
import threading
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from http import HTTPStatus
from pathlib import Path
from typing import Protocol

from taketurn.errors import TakeTurnError
from taketurn.window.adapters.selkies_cu import CuClient, direct_opener
from taketurn.window.adapters.selkies_ipc import (
    CU_TOKEN,
    DEFAULT_CONTROL_TIMEOUT_S,
    DesktopControlError,
    DesktopWindow,
)
from taketurn.window.adapters.selkies_wl import BUTTON_CODES, VirtualKeyboard
from taketurn.window.adapters.selkies_x11 import XWindow

HELD_NOTE = "left-button-down"
# The buttons that the Computer Use API can press now and let go of later.
HOLDABLE_BUTTONS = ("left",)

_DEFAULT_PORT = "3000"
_DEFAULT_USER = "abc"
_LONGEST_ANSWER = 1000000
_WHEEL_NOTCH = 10
_MOST_COPIES = 12
_COPY_PAUSE_S: float = 0.005


class WindowServer(Protocol):
    """What the matching asks of the X server."""

    def client_order(self) -> list[int]: ...
    def describe(self, window: int) -> XWindow | None: ...


class ImageServer(Protocol):
    """What :class:`OwnCopies` asks of the X server."""

    def image(self, window: int, x: int, y: int, width: int, height: int) -> tuple[bytes, bool]: ...
    def close(self) -> None: ...


# --- the list of windows ------------------------------------------------------------------------


def _place(raw: object) -> tuple[int, int, int, int]:
    if not isinstance(raw, list) or len(raw) != 4:
        raise ValueError("a place needs four numbers")
    x, y, width, height = (int(one) for one in raw)
    return x, y, width, height


class SelkiesWindows:
    """Client of the window list. Every question opens and closes its own connection."""

    def __init__(
        self, settings: Mapping[str, str], timeout_s: float = DEFAULT_CONTROL_TIMEOUT_S
    ) -> None:
        port = settings.get("CUSTOM_PORT", "")
        self.url = (
            f"http://127.0.0.1:{port if port.isdigit() else _DEFAULT_PORT}/api/pelorus/desktop"
        )
        self._timeout_s = timeout_s
        self._opener = direct_opener()
        user = settings.get("SELKIES_BASIC_AUTH_USER") or settings.get("CUSTOM_USER")
        password, master = settings.get("PASSWORD"), settings.get("SELKIES_MASTER_TOKEN")
        self._headers = {"Accept": "application/json"}
        if password:
            pair = f"{user or _DEFAULT_USER}:{password}".encode()
            self._headers["Authorization"] = "Basic " + base64.b64encode(pair).decode("ascii")
        elif master and master.isascii() and master.isprintable():
            self._headers["Authorization"] = "Bearer " + master

    def _ask(self) -> dict[str, object]:
        request = urllib.request.Request(self.url, headers=self._headers)
        try:
            with self._opener.open(request, timeout=self._timeout_s) as answer:
                raw = answer.read(_LONGEST_ANSWER + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == HTTPStatus.NOT_FOUND:
                raise DesktopControlError(
                    "this Selkies desktop does not list its windows. "
                    "Start it with SELKIES_PELORUS=true"
                ) from None
            if exc.code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
                raise DesktopControlError(
                    "the Selkies desktop refused to list its windows. TakeTurn needs the "
                    "desktop's PASSWORD or SELKIES_MASTER_TOKEN"
                ) from None
            raise DesktopControlError(f"{self.url} answered with error {exc.code}") from None
        if len(raw) > _LONGEST_ANSWER:
            raise DesktopControlError("the Selkies desktop sent too much")
        try:
            found = json.loads(raw)
        except ValueError as exc:
            raise DesktopControlError(f"the Selkies desktop sent no JSON: {exc}") from exc
        if not isinstance(found, dict):
            raise DesktopControlError("the Selkies desktop sent no list of windows")
        return found

    def windows(self) -> list[DesktopWindow]:
        """Return what the desktop shows, the topmost first.

        No entry names its X window yet; :func:`match_windows` does that. Menus and panels that
        Selkies draws itself lie above all windows and belong to no process.
        """
        answer = self._ask()
        try:
            shown = [self._window(raw) for raw in answer["windows"] if raw["mapped"]]  # type: ignore[attr-defined]
            drawn = [
                DesktopWindow(0, *_place(raw["rect"]), "", False, False, xid=0)
                for raw in answer["surfaces"]  # type: ignore[attr-defined]
            ]
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise DesktopControlError(
                f"the Selkies desktop described a window in no known way: {type(exc).__name__}"
            ) from exc
        return drawn + shown[::-1]

    @staticmethod
    def _window(raw: Mapping[str, object]) -> DesktopWindow:
        x11 = raw["protocol"] == "x11"
        pid = raw["pid"]
        return DesktopWindow(
            # What the desktop says about an X11 program is only what that program says itself.
            pid=pid if isinstance(pid, int) and not x11 else 0,
            **dict(zip(("x", "y", "width", "height"), _place(raw["rect"]), strict=True)),
            title=str(raw["title"] or ""),
            minimized=bool(raw["minimized"] or raw["other_desktop"] or raw["shaded"]),
            focused=bool(raw["focused"]),
            xid=0,
            frame=_place(raw["frame"]),
            order=int(str(raw["id"])) if x11 else None,
        )

    def focused(self) -> DesktopWindow | None:
        """Return the window that has the keyboard, or None."""
        return next((one for one in self.windows() if one.focused), None)


def _look(title: str, *place: int) -> tuple[object, ...]:
    """Return what a window looks like in both lists. They may read other letters differently."""
    return "".join(one for one in title if one.isascii() and one.isprintable()), *place


def match_windows(listed: Sequence[DesktopWindow], server: WindowServer) -> list[DesktopWindow]:
    """Return the entries of the desktop with the X window and the process that each stands for.

    An entry and an X window belong together when title and place are the same. Between windows that
    look alike, the order in which they were opened decides. Such a guess can be wrong only when one
    of them was hidden and shown again. TakeTurn then finds a window that is not in front, or whose
    picture is another one, and refuses. An entry that fits no X window stays without a process, so
    it counts as something foreign.
    """
    alike: dict[tuple[object, ...], list[XWindow]] = {}
    for xid in server.client_order():
        one = server.describe(xid)
        if one is not None:
            key = _look(one.title, one.x, one.y, one.width, one.height)
            alike.setdefault(key, []).append(one)
    entries: dict[tuple[object, ...], list[int]] = {}
    for index, entry in enumerate(listed):
        if entry.order is not None:
            key = _look(entry.title, entry.x, entry.y, entry.width, entry.height)
            entries.setdefault(key, []).append(index)
    found = list(listed)
    for key, places in entries.items():
        windows = alike.get(key, [])
        if len(windows) != len(places):
            continue
        places.sort(key=lambda index: listed[index].order or 0)
        for index, window in zip(places, windows, strict=True):
            found[index] = replace(listed[index], xid=window.xid, pid=window.pid or 0)
    return found


# --- pictures -----------------------------------------------------------------------------------


type Area = tuple[int, int, int, int]
"""Left, top, right and bottom of a part of a picture."""


def _blank(pixels: bytearray, width: int, areas: Sequence[Area]) -> None:
    for left, top, right, bottom in areas:
        nothing = bytes((right - left) * 4)
        for row in range(top, bottom):
            start = (row * width + left) * 4
            pixels[start : start + len(nothing)] = nothing


def find_copy(
    shot: bytes,
    copies: Iterable[tuple[bytes, bool]],
    width: int,
    skipped: Sequence[Area] = (),
    needs_rest: bool = False,
) -> bytes | None:
    """Return the copy that a picture of the screen is equal to, or None.

    Args:
        shot: Picture of the screen, RGBA.
        copies: What the X server had for the same part of the window: BGRA pixels, and whether the
            window can let through what lies below. Pixels that do are not compared.
        width: Pixels in one row.
        skipped: Parts that are not compared, because the pointer or the program's own menus lie
            there.
        needs_rest: Whether something must be left to compare after that.
    """
    seen = bytearray(shot)
    seen[0::4], seen[2::4] = seen[2::4], seen[0::4]
    opaque = b"\xff" * (len(seen) // 4)
    seen[3::4] = opaque
    _blank(seen, width, skipped)
    if needs_rest and not any(seen[3::4]):
        return None
    for copy, see_through in copies:
        if len(copy) != len(shot):
            continue
        own = bytearray(copy)
        own[3::4] = opaque
        _blank(own, width, skipped)
        if own == seen and not see_through:
            return copy
        if see_through:
            solid = copy[3::4].translate(bytes(255) + b"\xff")
            if not any(solid):
                continue  # nothing of this window can be checked
            mask = bytearray(len(own))
            mask[0::4] = mask[1::4] = mask[2::4] = solid
            differs = int.from_bytes(own, "little") ^ int.from_bytes(seen, "little")
            if not differs & int.from_bytes(mask, "little"):
                return copy
    return None


def without_pointer(shot: bytes, copy: bytes, width: int, area: Area) -> bytes:
    """Return the picture with the window's own pixels where the pointer lies."""
    left, top, right, bottom = area
    pixels = bytearray(shot)
    for row in range(top, bottom):
        start, end = (row * width + left) * 4, (row * width + right) * 4
        own = bytearray(copy[start:end])
        own[0::4], own[2::4] = own[2::4], own[0::4]
        own[3::4] = b"\xff" * (right - left)
        pixels[start:end] = own
    return bytes(pixels)


class OwnCopies:
    """Collects what the X server has for a part of a window, again and again, until it is closed.

    A desktop that nobody looks at paints a few times a second. A picture of it shows the window as
    it was a moment ago. So one copy is not enough when something in the window moves.
    """

    def __init__(self, connect: Callable[[], ImageServer], window: int, part: Area) -> None:
        left, top, right, bottom = part
        self.part = part
        self._place = window, left, top, right - left, bottom - top
        self._copies: deque[tuple[bytes, bool]] = deque(maxlen=_MOST_COPIES)
        self._over = threading.Event()
        self._server = connect()
        self._thread = threading.Thread(target=self._collect, name="taketurn-copies", daemon=True)
        self._thread.start()

    def _collect(self) -> None:
        while not self._over.is_set():
            try:
                copy = self._server.image(*self._place)
            except OSError:  # the window is not there now. The next look may find it
                copy = None
            if copy is not None and (not self._copies or self._copies[-1] != copy):
                self._copies.append(copy)
            self._over.wait(_COPY_PAUSE_S)

    def newest_first(self) -> list[tuple[bytes, bool]]:
        """Return the different copies collected so far."""
        return list(self._copies.copy())[::-1]

    def close(self) -> None:
        """Stop collecting."""
        self._over.set()
        self._thread.join()
        self._server.close()


# --- input --------------------------------------------------------------------------------------


class DesktopInputError(OSError):
    """The Computer Use API did not take an action."""


class DesktopInput(VirtualKeyboard):
    """A virtual keyboard, and the pointer of the Computer Use API.

    The desktop frees held keys by itself when this process dies, but not the left button. So a note
    lies next to the seat lock while that button is down. Whoever has the seat next finds the note
    and lets go first, see :meth:`start`.
    """

    def __init__(self, path: str, computer_use: CuClient, note: Path) -> None:
        self._cu = computer_use
        self._note = note
        self._left_down = False
        self._ask("record_status")  # shows that the API is there and takes the token
        super().__init__(path)

    def _ask(self, action: str, **more: object) -> None:
        try:
            if action == "record_status":
                self._cu.record_status()
            else:
                self._cu.post(action, **more)
        except TakeTurnError as exc:
            raise DesktopInputError(str(exc)) from exc

    def start(self) -> None:
        """Let go of a button that an ended session left down. Only for the owner of the seat."""
        if os.path.lexists(self._note):
            self._let_go()

    def _let_go(self) -> None:
        self._ask("left_mouse_up")
        self._left_down = False
        self._note.unlink(missing_ok=True)

    def move(self, x: int, y: int) -> None:
        """Move the pointer to a pixel of the desktop."""
        self._ask("mouse_move", coordinate=[x, y])

    def button(self, code: int, down: bool) -> None:
        """Press or let go of the left button."""
        if code != BUTTON_CODES[0][1]:
            raise DesktopInputError("this desktop can only click with that button")
        if not down:
            self._let_go()
            return
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        os.close(os.open(self._note, flags, stat.S_IRUSR | stat.S_IWUSR))
        self._left_down = True
        self._ask("left_mouse_down")

    def click(self, code: int) -> None:
        """Press the right or the middle button and let go at once."""
        name = next(known for known, number in BUTTON_CODES if number == code)
        self._ask(f"{name}_click")

    def scroll(self, notches: int) -> None:
        """Turn the wheel. A positive number scrolls up."""
        self._ask(
            "scroll",
            scroll_direction="up" if notches > 0 else "down",
            scroll_amount=abs(notches) * _WHEEL_NOTCH,
        )

    def close(self) -> None:
        """Let go of everything and remove the keyboard."""
        if self._left_down:
            with contextlib.suppress(OSError):  # the note stays, and the next session does it
                self._let_go()
        super().close()


def computer_use_token(settings: Mapping[str, str]) -> str:
    """Return the token of the Computer Use API.

    Raises:
        DesktopControlError: If there is none. This desktop then has no pointer.
    """
    token = settings.get(CU_TOKEN, "")
    if not re.fullmatch(r"[!-~]+", token):
        raise DesktopControlError(
            f"this Selkies desktop has no usable {CU_TOKEN}, so it takes no pointer input. "
            "Start it with that setting and with PIXELFLUX_CU=5000"
        )
    return token


__all__ = [
    "HELD_NOTE",
    "HOLDABLE_BUTTONS",
    "Area",
    "DesktopInput",
    "OwnCopies",
    "SelkiesWindows",
    "computer_use_token",
    "find_copy",
    "match_windows",
    "without_pointer",
]
