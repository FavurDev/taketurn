"""A model of a Selkies desktop, for tests that must run anywhere.

It keeps the rules that matter: one keyboard and one pointer, windows in an order, and a server that
says who received each event. A test can break any of these rules at any moment through ``before``
and ``lie``. What it cannot show is that a real desktop follows these rules. That is what
``tests/linux/test_selkies_live.py`` is for.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

from taketurn.window.adapters.selkies_desktop import DesktopLinks
from taketurn.window.adapters.selkies_ipc import DesktopWindow
from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter
from taketurn.window.adapters.selkies_x11 import (
    BUTTON_PRESS,
    BUTTON_RELEASE,
    KEY_PRESS,
    KEY_RELEASE,
    MOTION_NOTIFY,
    SeenEvent,
    XWindow,
)

ROOT = 1
MASK = ~0xFFFFF & 0xFFFFFFFF
FIRST_KEYCODE = 9
_NAMED = (0xFFE1, 0xFFE3, 0xFFE9, 0xFF0D)
_PLAIN = "abcdefghijklmnopqrstuvwxyz1234567890 "
_SHIFTED = "ABCDEFGHIJKLMNOPQRSTUVWXYZ!@#$%^&*()\0"
KEY_ROWS = [(one, 0) for one in _NAMED] + [
    (ord(low), ord(high)) for low, high in zip(_PLAIN, _SHIFTED, strict=True)
]
BUTTONS = {0x110: (1, 0x100), 0x111: (3, 0x400), 0x112: (2, 0x200)}


@dataclass
class ModelDesktop:
    """Windows from the lowest to the highest, and one keyboard and pointer for all of them."""

    width: int = 1920
    height: int = 1080
    windows: list[XWindow] = field(default_factory=list)
    shown: dict[int, tuple[int, int, int, int]] = field(default_factory=dict)
    starts: dict[int, int] = field(default_factory=dict)
    received: list[tuple[int, str, object]] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    down: set[int] = field(default_factory=set)
    buttons: int = 0
    place: tuple[int, int] = (0, 0)
    order_changes: int = 0
    active: int | None = None
    dialog_of: dict[int, int] = field(default_factory=dict)
    focus_works: bool = True
    half_focused: bool = False  # the desktop has decided, and the X server has nobody
    mendable: bool = True
    records: bool = True
    before: Callable[[str], None] = lambda _what: None
    open_devices: int = 0
    open_witnesses: int = 0
    open_links: int = 0
    pending: list[SeenEvent] = field(default_factory=list)
    has_labwc: bool = True
    # Only without labwc. The X server has its own order, and nobody tells it about a raised window.
    server_order: list[int] = field(default_factory=list)
    pinned: set[int] = field(default_factory=set)  # always on top, and the list does not say so
    menu_focus: int = 0  # the menu that has the focus of the X server
    menu_note: int = 0  # what the note about the active window says meanwhile
    late_pictures: int = 0  # so many pictures still show what was there before
    cursor: tuple[int, int, int, int] | None = None  # where the pointer is painted
    cursor_known: bool = True  # whether the X server has heard of it

    def add(self, pid: int | None, title: str = "", **more: object) -> XWindow:
        number = len(self.windows) + 1
        facts: dict[str, object] = {
            "xid": number * 0x200000 + 0xF,
            "title": title or f"app-{pid}",
            "wm_class": "app",
            "pid": pid,
            "x": 0,
            "y": 0,
            "width": self.width,
            "height": self.height,
            "viewable": True,
            "override_redirect": False,
            **more,
        }
        window = XWindow(**facts)  # type: ignore[arg-type]
        self.windows.append(window)
        self.server_order.append(window.xid)
        if not window.override_redirect:
            self.active = window.xid
        if pid is not None:
            self.starts.setdefault(pid, 1000 + pid)
        self.order_changes += 1
        return window

    def remove(self, pid: int) -> None:
        self.windows = [one for one in self.windows if one.pid != pid]
        self.starts.pop(pid, None)
        self.order_changes += 1

    def raise_window(self, xid: int) -> None:
        """Raise and focus a window. With labwc its dialogs stay above it."""
        self.menu_focus = 0
        if not self.has_labwc:
            self.windows.sort(key=lambda one: one.xid == xid)
            self.active = xid
            return
        self.windows.sort(
            key=lambda one: (one.xid == xid) + 2 * (self.dialog_of.get(one.xid) == xid)
        )
        self.active = xid
        self.order_changes += 1

    def managed(self) -> list[XWindow]:
        return [one for one in self.windows if not one.override_redirect]

    def with_focus(self) -> XWindow | None:
        managed = self.managed()
        chosen = [one for one in managed if one.xid == self.active] or managed[-1:]
        return chosen[0] if chosen else None

    def in_server(self) -> list[XWindow]:
        """Return the windows as the X server has them, the lowest first."""
        if self.has_labwc:
            return self.windows
        return sorted(self.windows, key=lambda one: self.server_order.index(one.xid))

    def on_screen(self) -> list[XWindow]:
        """Return the windows as the screen shows them, the lowest first."""
        return sorted(self.windows, key=lambda one: one.xid in self.pinned)

    def under_pointer(self) -> XWindow | None:
        x, y = self.place
        for one in reversed(self.in_server()):
            if one.x <= x < one.x + one.width and one.y <= y < one.y + one.height:
                return one
        return None

    def hand_over(self, window: XWindow | None, kind: int, detail: int, what: object) -> None:
        if window is None or window.pid is None:
            return
        self.received.append(
            (
                window.pid,
                {KEY_PRESS: "key", KEY_RELEASE: "key_up"}.get(
                    kind, {BUTTON_PRESS: "button", BUTTON_RELEASE: "button_up"}.get(kind, "move")
                ),
                what,
            )
        )
        if self.records:
            self.pending.append(SeenEvent(window.xid & MASK, kind, detail, window.xid))

    def keys_of(self, pid: int) -> str:
        """Return the characters that a program received."""
        return "".join(
            str(what) for who, kind, what in self.received if who == pid and kind == "key"
        )

    def links(self) -> DesktopLinks:
        return DesktopLinks(
            connect=lambda: ModelServer(self),  # type: ignore[arg-type,return-value]
            witness=lambda: ModelWitness(self),
            devices=lambda _width, _height: ModelDevices(self),
            control=ModelControl(self),
            screen=ModelScreen(self),
            process_start=self.starts.get,
            has_labwc=self.has_labwc,
            pointer_place=None if self.has_labwc else lambda: self.place,
        )

    def adapter(self, seat: Path, **more: object) -> SelkiesWaylandAdapter:
        return SelkiesWaylandAdapter(
            links=self.links(),
            seat_directory=seat,
            sleep_fn=lambda _seconds: None,
            **more,  # type: ignore[arg-type]
        )


class ModelServer:
    min_keycode = FIRST_KEYCODE
    client_mask = MASK
    root = ROOT

    def __init__(self, desktop: ModelDesktop) -> None:
        self._desktop = desktop
        self.width, self.height = desktop.width, desktop.height
        desktop.open_links += 1

    @property
    def order_changes(self) -> int:
        return self._desktop.order_changes

    def client_list(self) -> list[int]:
        return [one.xid for one in self._desktop.managed()]

    def client_order(self) -> list[int]:
        return sorted(self.client_list())

    def active_window(self) -> int:
        if self._desktop.menu_focus:
            return self._desktop.menu_note
        found = self._desktop.with_focus()
        return found.xid if found else 0

    def input_focus(self) -> int:
        if self._desktop.menu_focus:
            return self._desktop.menu_focus
        return 1 if self._desktop.half_focused else self.active_window()

    def tree(self, window: int) -> tuple[int, list[int]]:
        return (ROOT, [one.xid for one in self._desktop.in_server()] if window == ROOT else [])

    def pointer(self) -> tuple[int, int, int, int]:
        under = self._desktop.under_pointer()
        return (under.xid if under else 0, *self._desktop.place, self._desktop.buttons)

    def pressed_keys(self) -> frozenset[int]:
        return frozenset(self._desktop.down)

    def keyboard(self) -> list[tuple[int, ...]]:
        return list(KEY_ROWS)

    def describe(self, window: int) -> XWindow | None:
        return next((one for one in self._desktop.windows if one.xid == window), None)

    def client_pid(self, resource: int) -> int | None:
        for one in self._desktop.windows:
            if one.xid & MASK == resource & MASK:
                return one.pid
        return None

    def activate(self, window: int) -> None:
        self._desktop.log.append(f"activate {window:x}")
        if self._desktop.focus_works:
            self._desktop.raise_window(window)

    def takes_focus(self, _window: int) -> bool:
        return self._desktop.mendable

    def set_input_focus(self, window: int) -> None:
        found = self._desktop.with_focus()
        assert found is not None and found.xid == window, "the focus of another window"
        self._desktop.log.append(f"set_input_focus {window:x}")
        self._desktop.half_focused = False

    def put_below(self, window: int, other: int) -> None:
        order = self._desktop.server_order
        order.remove(window)
        order.insert(order.index(other), window)
        self._desktop.log.append(f"put_below {window:x} {other:x}")

    def image(self, window: int, _x: int, _y: int, width: int, height: int) -> tuple[bytes, bool]:
        found = self.describe(window)
        if found is None:
            raise OSError("no such window")
        return bytes((0, 0, (found.pid or 0) % 256, 0)) * (width * height), False

    def cursor_area(self) -> tuple[int, int, int, int] | None:
        return self._desktop.cursor if self._desktop.cursor_known else None

    def watch_order(self) -> None: ...

    def close(self) -> None:
        self._desktop.open_links -= 1


class ModelWitness:
    def __init__(self, desktop: ModelDesktop) -> None:
        self._desktop = desktop
        desktop.pending.clear()
        desktop.open_witnesses += 1

    def seen(self) -> Iterator[SeenEvent]:
        events, self._desktop.pending = self._desktop.pending, []
        yield from events

    def close(self) -> None:
        self._desktop.open_witnesses -= 1


class ModelDevices:
    def __init__(self, desktop: ModelDesktop) -> None:
        self._desktop = desktop
        desktop.open_devices += 1

    def start(self) -> None: ...

    def key(self, code: int, down: bool) -> None:
        self._desktop.before("key_down" if down else "key_up")
        keycode = code + 8
        target = self._desktop.with_focus()
        plain, shifted = KEY_ROWS[keycode - FIRST_KEYCODE]
        if down:
            self._desktop.down.add(keycode)
        else:
            self._desktop.down.discard(keycode)
        sign = shifted if FIRST_KEYCODE in self._desktop.down and shifted else plain
        char = chr(sign) if sign < 0x100 else ""
        self._desktop.hand_over(target, KEY_PRESS if down else KEY_RELEASE, keycode, char)

    def modifiers(self, held: int) -> None: ...

    def move(self, x: int, y: int) -> None:
        self._desktop.before("move")
        self._desktop.place = (x, y)
        self._desktop.hand_over(self._desktop.under_pointer(), MOTION_NOTIFY, 0, (x, y))

    def button(self, code: int, down: bool) -> None:
        self._desktop.before("button_down" if down else "button_up")
        number, bit = BUTTONS[code]
        self._desktop.buttons = (
            self._desktop.buttons | bit if down else self._desktop.buttons & ~bit
        )
        kind = BUTTON_PRESS if down else BUTTON_RELEASE
        self._desktop.hand_over(self._desktop.under_pointer(), kind, number, self._desktop.place)

    def click(self, code: int) -> None:
        self.button(code, True)
        self.button(code, False)

    def scroll(self, notches: int) -> None:
        self._desktop.before("scroll")
        number = 4 if notches > 0 else 5
        self._desktop.hand_over(self._desktop.under_pointer(), BUTTON_PRESS, number, notches)

    def settle(self) -> None: ...

    def close(self) -> None:
        self._desktop.open_devices -= 1
        self._desktop.down.clear()
        self._desktop.buttons = 0


class ModelControl:
    def __init__(self, desktop: ModelDesktop) -> None:
        self._desktop = desktop

    def windows(self) -> list[DesktopWindow]:
        managed, focused = self._desktop.managed(), self._desktop.with_focus()
        found = []
        for one in reversed(managed):
            x, y, width, height = self._desktop.shown.get(
                one.xid, (one.x, one.y, one.width, one.height)
            )
            if not self._desktop.has_labwc:  # it names neither the process nor the X window
                place = (x, y, width, height)
                found.append(
                    DesktopWindow(
                        *(0, *place, one.title, False, one is focused),
                        **{"xid": 0, "frame": place, "order": one.xid},
                    )
                )
                continue
            found.append(
                DesktopWindow(one.pid or 0, x, y, width, height, one.title, False, one is focused)
            )
        return found

    def focused(self) -> DesktopWindow | None:
        return next((one for one in self.windows() if one.focused), None)


class ModelScreen:
    def __init__(self, desktop: ModelDesktop) -> None:
        self._desktop = desktop

    def read(self, x: int, y: int, width: int, height: int) -> tuple[int, int, bytes]:
        """Return a picture in which every pixel names the process on top."""
        self._desktop.before("picture")
        if self._desktop.late_pictures:
            self._desktop.late_pictures -= 1
            return width, height, bytes((1, 2, 3, 255)) * (width * height)
        shown = [
            one
            for one in self._desktop.on_screen()
            if one.x <= x < one.x + one.width and one.y <= y < one.y + one.height
        ]
        top = shown[-1].pid or 0
        pixels = bytearray(bytes((top % 256, 0, 0, 255)) * (width * height))
        if self._desktop.cursor:
            left, upper, right, lower = self._desktop.cursor
            for row in range(max(upper, y), min(lower, y + height)):
                for column in range(max(left, x), min(right, x + width)):
                    start = ((row - y) * width + column - x) * 4
                    pixels[start : start + 4] = b"\xff\xff\xff\xff"
        return width, height, bytes(pixels)


def moved(window: XWindow, **facts: object) -> XWindow:
    """Return the window with some facts changed."""
    return replace(window, **facts)  # type: ignore[arg-type]
