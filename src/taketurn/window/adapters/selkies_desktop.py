"""The Selkies desktop as one thing: who owns a window, what lies on top, and who got the input.

Every action goes through the same steps, in this order:

1. The window must still be the one that was bound: same window id, same process, and the same
   start time of that process. A recycled number is refused.
2. The window comes to the front, and three sources must agree that it has the focus: the
   compositor, the window manager's own note, and the X server.
3. The input is sent.
4. The X server is seen handing exactly that event to the owner of the window.

Until step 3 a failure is a refusal, and nothing was sent. After it, everything short of a seen
delivery is an :class:`~taketurn.errors.InputDeliveryUncertainError`.

No helper program is started here. Everything runs over local sockets that this process owns, so
there is nothing to reap, and closing them is the whole teardown.
"""

from __future__ import annotations

import contextlib
import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from taketurn.errors import (
    CapabilityUnavailableError,
    InputDeliveryUncertainError,
    InputRejectedError,
    ObservationError,
    SeatBusyError,
    TakeTurnError,
    WindowFocusError,
    WindowNotFoundError,
    WindowOwnershipError,
)
from taketurn.window.adapters.base import (
    DeliveryReceipt,
    KeyAction,
    PointerAction,
    WindowAdapterError,
)
from taketurn.window.adapters.selkies_api import (
    HELD_NOTE,
    HOLDABLE_BUTTONS,
    Area,
    DesktopInput,
    OwnCopies,
    SelkiesWindows,
    computer_use_token,
    find_copy,
    match_windows,
    without_pointer,
)
from taketurn.window.adapters.selkies_cu import CuClient
from taketurn.window.adapters.selkies_ipc import (
    BROKEN_ANSWER,
    CONTROL_SOCKET_NAME,
    DEFAULT_RUNTIME_DIR,
    DISPLAY_SOCKETS,
    DesktopControl,
    DesktopWindow,
    desktop_settings,
)
from taketurn.window.adapters.selkies_keys import SHIFT_KEYSYM, KeyMap, KeyStroke
from taketurn.window.adapters.selkies_seat import SEAT_DIRECTORY_NAME
from taketurn.window.adapters.selkies_wl import (
    BUTTON_CODES,
    VIRTUAL_KEYBOARD,
    VIRTUAL_POINTER,
    ScreenReader,
    VirtualInput,
    WaylandConnection,
)
from taketurn.window.adapters.selkies_x11 import (
    XProtocolError,
    BUTTON_PRESS,
    BUTTON_RELEASE,
    KEY_PRESS,
    KEY_RELEASE,
    MOTION_NOTIFY,
    EventWitness,
    SeenEvent,
    XConnection,
    XWindow,
)
from taketurn.window.models import WindowSelector

DEFAULT_DISPLAY = ":0"
DEFAULT_WAYLAND_DISPLAY = "wayland-0"

_FOCUS_TIMEOUT_S: float = 2.0
_CONFIRM_TIMEOUT_S: float = 2.0
_MEND_AFTER_S: float = 0.05
_POLL_S: float = 0.001
# How long the X server may take to report an event that it has already handled.
_RECORD_GRACE_S: float = 0.05
_CAPTURE_ATTEMPTS = 5
_CU_TIMEOUT_S: float = 5.0
_LARGEST_CURSOR = 64
_MOST_WHEEL_STEPS = 1000
_FOCUS_PARENTS = 32

_HANDLE_RE = re.compile(r"^(0x[0-9a-f]+)(?:-(\d+)-(\d+))?$")

# X11 button number, and the bit that the server sets while the button is down.
_X_BUTTONS: tuple[tuple[str, int, int], ...] = (
    ("left", 1, 0x100),
    ("middle", 2, 0x200),
    ("right", 3, 0x400),
)
_WHEEL_UP = 4
_WHEEL_DOWN = 5


UNHOLDABLE_REASON = (
    "Selkies 2.3 has no virtual pointer. Its Computer Use API clicks with the right and the middle "
    "button, and holds down only the left one."
)
UNHOLDABLE_RECOVERY = "Click with that button, or drag with the left one."

# Keeps a program on the desktop's Xwayland, where TakeTurn can name the owner of its window. An
# empty WAYLAND_DISPLAY is needed: without the variable a program looks for "wayland-0" by itself.
_XWAYLAND_SETTINGS: tuple[tuple[str, str], ...] = (
    ("WAYLAND_DISPLAY", ""),
    ("GDK_BACKEND", "x11"),
    ("QT_QPA_PLATFORM", "xcb"),
    ("SDL_VIDEODRIVER", "x11"),
    ("MOZ_ENABLE_WAYLAND", "0"),
    ("ELECTRON_OZONE_PLATFORM_HINT", "x11"),
)


class DesktopUnavailableError(OSError):
    """This process cannot reach the parts of a Selkies desktop that the backend needs."""


def read_process_start(pid: int) -> int | None:
    """Return when a process started, in clock ticks since boot, or None when it is gone."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    fields = text.rpartition(")")[2].split()
    try:
        if fields[0] in ("Z", "X"):  # it has ended, and only its number is left
            return None
        return int(fields[19])
    except (IndexError, ValueError):
        return None


def xwayland_env(display: str) -> dict[str, str]:
    """Return the settings that keep a program on the Xwayland of a Selkies desktop."""
    return {"DISPLAY": display, **dict(_XWAYLAND_SETTINGS)}


@dataclass(frozen=True)
class WindowIdentity:
    """The three facts that make a window the bound one."""

    xid: int
    pid: int
    started: int

    @property
    def handle(self) -> str:
        """Return the identity as the handle text that sessions carry."""
        return f"0x{self.xid:x}-{self.pid}-{self.started}"


def parse_handle(handle: str) -> tuple[int, int | None, int | None]:
    """Return window id, process id and start time of a handle; the last two may be missing."""
    match = _HANDLE_RE.match(handle.lower())
    if match is None:
        raise WindowNotFoundError(WindowSelector(handle=handle or "?"))
    xid, pid, started = match.groups()
    return (
        int(xid, 16),
        int(pid) if pid is not None else None,
        int(started) if started is not None else None,
    )


@dataclass(frozen=True)
class OwnedWindow:
    """A window together with its checked identity."""

    identity: WindowIdentity
    window: XWindow


@dataclass(frozen=True)
class DesktopPaths:
    """Where the sockets of the desktop are."""

    runtime_dir: str
    control: str
    wayland: str
    display: str
    has_labwc: bool = True


class XLink(Protocol):
    """What the desktop asks of an X connection."""

    width: int
    height: int
    min_keycode: int
    client_mask: int
    root: int
    order_changes: int

    def client_list(self) -> list[int]: ...
    def client_order(self) -> list[int]: ...
    def cursor_area(self) -> tuple[int, int, int, int] | None: ...
    def image(self, window: int, x: int, y: int, width: int, height: int) -> tuple[bytes, bool]: ...
    def active_window(self) -> int: ...
    def input_focus(self) -> int: ...
    def tree(self, window: int) -> tuple[int, list[int]]: ...
    def pointer(self) -> tuple[int, int, int, int]: ...
    def pressed_keys(self) -> frozenset[int]: ...
    def keyboard(self) -> list[tuple[int, ...]]: ...
    def describe(self, window: int) -> XWindow | None: ...
    def client_pid(self, resource: int) -> int | None: ...
    def activate(self, window: int) -> None: ...
    def takes_focus(self, window: int) -> bool: ...
    def set_input_focus(self, window: int) -> None: ...
    def put_below(self, window: int, other: int) -> None: ...
    def watch_order(self) -> None: ...
    def close(self) -> None: ...


class Witness(Protocol):
    """What the desktop asks of the event witness."""

    def seen(self) -> Iterator[SeenEvent]: ...
    def close(self) -> None: ...


class InputLink(Protocol):
    """What the desktop asks of the virtual keyboard and pointer."""

    def start(self) -> None: ...
    def key(self, code: int, down: bool) -> None: ...
    def modifiers(self, held: int) -> None: ...
    def move(self, x: int, y: int) -> None: ...
    def button(self, code: int, down: bool) -> None: ...
    def click(self, code: int) -> None: ...
    def scroll(self, notches: int) -> None: ...
    def settle(self) -> None: ...
    def close(self) -> None: ...


class ControlLink(Protocol):
    """What the desktop asks of the compositor about its windows."""

    def windows(self) -> list[DesktopWindow]: ...
    def focused(self) -> DesktopWindow | None: ...


class PixelLink(Protocol):
    """What the desktop asks of the screen reader."""

    def read(self, x: int, y: int, width: int, height: int) -> tuple[int, int, bytes]: ...


@dataclass(frozen=True)
class DesktopLinks:
    """Opens each connection of the desktop. Tests put a model of a desktop here.

    ``has_labwc`` is False for Selkies 2.3 and later. Its list names no X window, its pictures run
    behind its list, and of the pointer buttons it can hold only the left one.
    """

    connect: Callable[[], XLink]
    witness: Callable[[], Witness]
    devices: Callable[[int, int], InputLink]
    control: ControlLink
    screen: PixelLink
    process_start: Callable[[int], int | None] = read_process_start
    has_labwc: bool = True
    pointer_place: Callable[[], tuple[int, int]] | None = None


def find_desktop(env: dict[str, str] | None = None, display: str | None = None) -> DesktopPaths:
    """Find the sockets of the Selkies desktop that this process belongs to.

    Raises:
        DesktopUnavailableError: If a part is missing. No other backend is tried instead.
    """
    resolved = dict(os.environ) if env is None else env
    marker = find_marker(resolved)
    if marker is None:
        raise DesktopUnavailableError(
            f"there is no {CONTROL_SOCKET_NAME} and no {DISPLAY_SOCKETS} socket of a Selkies "
            f"desktop in {resolved.get('XDG_RUNTIME_DIR', '').strip() or DEFAULT_RUNTIME_DIR}"
        )
    runtime, has_labwc, control = (
        str(marker.parent),
        marker.name == CONTROL_SOCKET_NAME,
        str(marker),
    )
    if not has_labwc:
        settings = desktop_settings(resolved)
        computer_use_token(settings)
        windows = SelkiesWindows(settings)
        windows.windows()  # says what is missing when the desktop does not list them
        control = windows.url
    return DesktopPaths(
        runtime_dir=runtime,
        control=control,
        wayland=_find_wayland(
            runtime,
            resolved.get("WAYLAND_DISPLAY", "").strip(),
            VIRTUAL_POINTER if has_labwc else VIRTUAL_KEYBOARD,
        ),
        display=_find_display(display, resolved.get("DISPLAY", "").strip()),
        has_labwc=has_labwc,
    )


def find_marker(env: Mapping[str, str]) -> Path | None:
    """Return the socket that shows that a Selkies desktop is here: labwc's, or Selkies' own."""
    runtime = env.get("XDG_RUNTIME_DIR", "").strip() or DEFAULT_RUNTIME_DIR
    folders = [Path(one) for one in dict.fromkeys((runtime, DEFAULT_RUNTIME_DIR))]
    for folder in folders:
        if (folder / CONTROL_SOCKET_NAME).exists():
            return folder / CONTROL_SOCKET_NAME
    for folder in folders:
        with contextlib.suppress(OSError):
            for found in sorted(folder.glob(DISPLAY_SOCKETS)):
                return found
    return None


def _find_wayland(runtime: str, named: str, needed: str) -> str:
    """Return the socket of the compositor that the applications use.

    A desktop with labwc has two. Only the inner one, which has the windows, takes a virtual pointer.
    """
    problems: list[str] = []
    for name in dict.fromkeys((DEFAULT_WAYLAND_DISPLAY, named)):
        if not name:
            continue
        path = name if name.startswith("/") else str(Path(runtime) / name)
        try:
            wire = WaylandConnection(path)
        except BROKEN_ANSWER as exc:
            problems.append(f"{path}: {exc}")
            continue
        try:
            if needed in wire.globals:
                return path
        finally:
            wire.close()
        problems.append(f"{path}: it has no {needed}")
    raise DesktopUnavailableError(
        "no Wayland compositor here takes virtual input (" + "; ".join(problems) + ")"
    )


def _find_display(asked: str | None, named: str) -> str:
    """Return the display of the desktop's own Xwayland.

    The image sets ``DISPLAY=:1`` for its X11 mode, so the variable alone proves nothing. A server
    counts only when it says itself that it is an Xwayland.
    """
    problems: list[str] = []
    for name in (asked,) if asked else dict.fromkeys((DEFAULT_DISPLAY, named)):
        if not name:
            continue
        try:
            link = XConnection(name)
        except (*BROKEN_ANSWER, ValueError) as exc:
            problems.append(f"{name}: {exc}")
            continue
        try:
            if link.extension("XWAYLAND") is not None:
                return name
        finally:
            link.close()
        problems.append(f"{name}: it is not an Xwayland")
    raise DesktopUnavailableError(
        "the desktop's Xwayland cannot be reached (" + "; ".join(problems) + ")"
    )


def real_links(paths: DesktopPaths) -> DesktopLinks:
    """Return the links to a real desktop."""
    if not paths.has_labwc:
        return _links_without_labwc(paths)
    return DesktopLinks(
        connect=lambda: XConnection(paths.display),
        witness=lambda: EventWitness(paths.display),
        devices=lambda width, height: VirtualInput(paths.wayland, width, height),
        control=DesktopControl(paths.control),
        screen=ScreenReader(paths.wayland),
    )


def _links_without_labwc(paths: DesktopPaths) -> DesktopLinks:
    settings = desktop_settings({**os.environ, "XDG_RUNTIME_DIR": paths.runtime_dir})
    note = Path(paths.runtime_dir) / SEAT_DIRECTORY_NAME / HELD_NOTE
    pointer = CuClient(token=computer_use_token(settings), timeout=_CU_TIMEOUT_S)
    return DesktopLinks(
        connect=lambda: XConnection(paths.display),
        witness=lambda: EventWitness(paths.display),
        devices=lambda _width, _height: DesktopInput(paths.wayland, pointer, note),
        control=SelkiesWindows(settings),
        screen=ScreenReader(paths.wayland),
        has_labwc=False,
        pointer_place=pointer.cursor_position,
    )


def _edges(one: DesktopWindow) -> Area:
    left, top, width, height = one.frame or (one.x, one.y, one.width, one.height)
    return left, top, left + width, top + height


def _overlap(one: Area, other: Area) -> bool:
    return one[0] < other[2] and other[0] < one[2] and one[1] < other[3] and other[1] < one[3]


@dataclass
class _Holds:
    """Keys and buttons that are down for one window."""

    keys: dict[int, KeyStroke] = field(default_factory=dict)
    buttons: dict[str, tuple[int, int]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.keys or self.buttons)


class SelkiesDesktop:
    """Checked access to the windows, the input and the pixels of one Selkies desktop.

    The caller holds the seat lease around everything except :meth:`list_windows`,
    :meth:`find` and :meth:`is_owned`.
    """

    def __init__(self, links: DesktopLinks) -> None:
        self._links = links
        self._lock = threading.RLock()
        self._x: XLink | None = None
        self._devices: InputLink | None = None
        self._witness: Witness | None = None
        self._holds: dict[str, _Holds] = {}
        self._pids: dict[int, int | None] = {}
        self._inside: dict[int, bool] = {}
        self._start_count()
        self.receipt: DeliveryReceipt | None = None

    def _start_count(self) -> None:
        """Forget what was learned about the last action."""
        self._steps = 0
        self._pressed = False
        self._by_record = False
        self._by_state = False
        self._elsewhere = False
        self._released_to: int | None = None
        self._later: list[SeenEvent] = []

    # --- connections ------------------------------------------------------------------------

    def _server(self) -> XLink:
        if self._x is None:
            link = self._links.connect()
            try:
                link.watch_order()
            except BaseException:
                link.close()
                raise
            self._x = link
        return self._x

    def _drop_server(self) -> None:
        link, self._x = self._x, None
        if link is not None:
            link.close()

    @contextlib.contextmanager
    def _asking(self, what: str) -> Iterator[None]:
        """Turn a broken connection into an error that says that nothing was sent."""
        try:
            yield
        except TakeTurnError:
            raise
        except BROKEN_ANSWER as exc:
            self._drop_server()
            raise WindowAdapterError(
                exc, f"The desktop did not answer while {what}: {exc}. Nothing was sent."
            ) from exc

    def _input(self) -> InputLink:
        if self._devices is None:
            server = self._server()
            self._devices = self._links.devices(server.width, server.height)
            self._devices.start()
        return self._devices

    def _drop_input(self) -> None:
        """Remove the virtual devices. The compositor lets go of all that they held down."""
        devices, self._devices = self._devices, None
        self._holds.clear()
        if devices is not None:
            devices.close()

    def rest(self) -> None:
        """Let go of everything and close every connection. The next use opens them again."""
        with self._lock:
            self._drop_input()
            self._drop_server()
            witness, self._witness = self._witness, None
            if witness is not None:
                witness.close()

    def rest_if_idle(self) -> None:
        """Close every connection, unless an action runs or something is held down."""
        with self._lock:
            if self._witness is None and not any(self._holds.values()):
                self.rest()

    # --- ownership --------------------------------------------------------------------------

    def screen_size(self) -> tuple[int, int]:
        """Return the size of the desktop."""
        with self._lock, self._asking("giving its size"):
            server = self._server()
            return server.width, server.height

    def _identify(self, window: XWindow) -> OwnedWindow | None:
        """Return the window with its identity, or None when no process can be named."""
        if window.pid is None:
            return None
        started = self._links.process_start(window.pid)
        if started is None:
            return None
        return OwnedWindow(WindowIdentity(window.xid, window.pid, started), window)

    def list_windows(self) -> list[OwnedWindow]:
        """Return every managed window whose owner is known."""
        try:
            return self._list_windows()
        except WindowAdapterError:  # the X server may have started anew since the last question
            return self._list_windows()

    def _list_windows(self) -> list[OwnedWindow]:
        with self._lock, self._asking("listing its windows"):
            server = self._server()
            described = [server.describe(xid) for xid in server.client_list()]
            owned = [self._identify(one) for one in described if one is not None]
            return sorted(
                (one for one in owned if one is not None), key=lambda one: one.identity.xid
            )

    def find(self, handle: str) -> OwnedWindow:
        """Return the bound window as it is now.

        Raises:
            WindowNotFoundError: If the window is gone.
            WindowOwnershipError: If its number now belongs to another process.
        """
        xid, pid, started = parse_handle(handle)
        try:
            found = self._look_up(xid)
        except WindowAdapterError:  # the X server may have started anew since the last question
            found = self._look_up(xid)
        if found is None:
            raise WindowNotFoundError(WindowSelector(handle=handle), pid=pid, handle=handle)
        if pid is not None and (found.identity.pid, found.identity.started) != (pid, started):
            raise WindowOwnershipError(requested_handle=handle, owned_handle=found.identity.handle)
        return found

    def _look_up(self, xid: int) -> OwnedWindow | None:
        with self._lock, self._asking("naming the owner of a window"):
            described = self._server().describe(xid)
            return self._identify(described) if described is not None else None

    def is_owned(self, handle: str) -> bool:
        """Return True while the window exists and still belongs to the bound process."""
        try:
            self.find(handle)
        except TakeTurnError:
            return False
        return True

    # --- focus and stacking -----------------------------------------------------------------

    def _top_of(self, window: int) -> int | None:
        """Return the top-level window that a window lies in, or None when there is none."""
        server = self._server()
        for _ in range(_FOCUS_PARENTS):
            if window in (0, 1, server.root):
                return None
            try:
                parent = server.tree(window)[0]
            except XProtocolError:  # it has just gone
                return None
            if parent in (0, server.root):
                return window
            window = parent
        return None

    def _same_top(self, window: int, target: OwnedWindow) -> bool:
        """Return True when a window lies in the bound one, or in the frame around both.

        Selkies 2.3 puts each window into a frame of its own. With labwc there are no frames.
        """
        xid = target.identity.xid
        if window == xid:
            return True
        top = self._top_of(window)
        return top is not None and top in (xid, self._top_of(xid))

    def _listed(self) -> list[DesktopWindow]:
        """Return the windows as the compositor has them, the topmost first."""
        listed = self._links.control.windows()
        return listed if self._links.has_labwc else match_windows(listed, self._server())

    def _in_focus(self) -> DesktopWindow | None:
        """Return the window that the compositor gives the keyboard to."""
        if self._links.has_labwc:
            return self._links.control.focused()
        return next((one for one in self._listed() if one.focused), None)

    @staticmethod
    def _stands_for(one: DesktopWindow, target: OwnedWindow) -> bool:
        """Return True when an entry of the compositor is the bound window, as far as it says."""
        return one.pid == target.identity.pid and one.xid in (None, target.identity.xid)

    def _is_part(self, top: int, target: OwnedWindow) -> bool:
        """Return True for the bound window itself, and for a menu or pop-up of its process.

        Another ordinary window of the same process is not part of it. A session is bound to one
        window, and a dialog is another one.
        """
        if self._same_top(top, target):
            return True
        found = self._server().describe(top)
        return found is not None and found.override_redirect and found.pid == target.identity.pid

    def _has_focus(self, target: OwnedWindow) -> bool:
        """Return True when all three sources give the keyboard to the window.

        On Selkies 2.3 an open menu of the program can take the focus of the X server, and the note
        about the active window then names that menu or nothing. This counts as agreement, because
        the desktop still names the window, and the X server the window or its menu. To bring the
        window to the front again would close the menu.
        """
        server = self._server()
        top = self._top_of(server.input_focus())
        if top is None or not self._is_part(top, target):
            return False
        active = server.active_window()
        if not self._same_top(active, target):
            if self._links.has_labwc:
                return False
            noted = self._top_of(active)
            if noted is None and self._same_top(top, target):
                return False
            if noted is not None and not self._is_part(noted, target):
                return False
        focused = self._in_focus()
        return focused is not None and self._stands_for(focused, target)

    def bring_front(self, handle: str) -> bool:
        """Raise and focus the window. Return False when it does not get the focus in time."""
        target = self.find(handle)
        with self._lock, self._asking("giving a window the focus"):
            self._refuse_other_holds(handle)
            if self._has_focus(target):
                return True
            self._server().activate(target.identity.xid)
            started = time.monotonic()
            mend_at = started + _MEND_AFTER_S
            while (now := time.monotonic()) < started + _FOCUS_TIMEOUT_S:
                if self._has_focus(target):
                    return True
                if now >= mend_at:
                    self._mend_focus(target)
                    mend_at = now + _MEND_AFTER_S
                time.sleep(_POLL_S)
        return False

    def _mend_focus(self, target: OwnedWindow) -> None:
        """Finish a change of focus that the desktop made only halfway.

        On a busy desktop a new window can get the focus before the X server is ready for that. The
        desktop then says that the window has the keyboard, while the X server has given it to
        nobody, and it stays like that. So the X server is told what the desktop has decided
        already.

        With labwc, a focus that any other window has is never taken away like this. Selkies 2.3
        names the very window that it has decided for, while the X server can go on giving the keys
        to the one before. There the word of the desktop is enough.
        """
        server, xid = self._server(), target.identity.xid
        if self._links.has_labwc and (
            server.active_window() != xid or server.input_focus() not in (0, 1)
        ):
            return
        focused = self._in_focus()
        if focused is None or not self._stands_for(focused, target):
            return
        with contextlib.suppress(XProtocolError):  # not ready yet, or it has just gone
            if server.takes_focus(xid):
                server.set_input_focus(xid)

    def _mend_order(self, target: OwnedWindow, lower: Sequence[int]) -> None:
        """Tell the X server that some windows lie below the bound one, as the screen shows.

        Selkies 2.3 raises a window on the screen and never tells the X server. That one decides by
        its own order who gets a click, so the click would go to a program further down.
        """
        server, frame = self._server(), self._top_of(target.identity.xid)
        tops = server.tree(server.root)[1]
        if frame not in tops:
            return
        wrong = {self._top_of(xid) for xid in lower}
        for top in tops[tops.index(frame) + 1 :]:  # the lowest first, so that they keep their order
            if top in wrong:
                with contextlib.suppress(XProtocolError):  # it has just gone
                    server.put_below(top, frame)

    def _require_front(self, handle: str) -> OwnedWindow:
        """Return the window once it is owned, in front and focused, or refuse."""
        if not self.bring_front(handle):
            raise WindowFocusError(
                attempts=1, interval_ms=int(_FOCUS_TIMEOUT_S * 1000), handle=handle
            )
        return self.find(handle)

    def _shown_in_place(self, target: OwnedWindow) -> bool:
        """Return True when the desktop shows the window where the X server says it is.

        A window that was just opened or resized has its new size on the X server first. Until its
        program has painted that size, the desktop still shows the old one. The rest of the area
        belongs to whatever lies below, and a click there would go to that other program.
        """
        now = self._server().describe(target.identity.xid)
        if now is None:
            return False
        place = (now.x, now.y, now.width, now.height)
        return any(
            one.focused
            and self._stands_for(one, target)
            and (one.x, one.y, one.width, one.height) == place
            for one in self._listed()
        )

    def _require_shown(self, handle: str) -> OwnedWindow | None:
        """Return the window in front and shown in place, or None when it does not settle."""
        deadline = time.monotonic() + _FOCUS_TIMEOUT_S
        while True:
            target = self._require_front(handle)
            with self._lock, self._asking("showing a window"):
                if self._shown_in_place(target):
                    return self.find(handle)
            if time.monotonic() >= deadline:
                return None
            time.sleep(_POLL_S)

    def _cover(self, target: OwnedWindow, x: int, y: int, width: int, height: int) -> str | None:
        """Return what lies on top of a part of the window, or None when it is in full view."""
        for one in self._listed():
            if self._stands_for(one, target) and one.focused:
                break
            if not one.minimized and one.overlaps(x, y, width, height):
                if not one.pid:
                    return "a part of the desktop, or a window that nobody can be named for,"
                if one.pid == target.identity.pid:
                    return "another window of the same program (attach to that one to use it)"
                return f"a window of process {one.pid}"
        else:
            return "the desktop does not list the window"
        server = self._server()
        for xid in server.tree(server.root)[1]:
            top = server.describe(xid)
            if (
                top is not None
                and top.override_redirect
                and top.viewable
                and top.pid != target.identity.pid
                and top.x < x + width
                and x < top.x + top.width
                and top.y < y + height
                and y < top.y + top.height
            ):
                return f"a pop-up of process {top.pid}"
        return None

    def _cover_on_screen(self, target: OwnedWindow, x: int, y: int) -> str | None:
        """Return what may lie on top of a point, or None when the screen shows the window there.

        The list of Selkies 2.3 does not say which windows always stay on top. So for each other X11
        window at this point, the screen must show the bound window where the two overlap. Then the
        X server is told so too. A native Wayland window needs no such look: the X server would not
        see the pointer arrive under one.

        While a button is held this is not asked, because the X server sends everything to the
        window that got the press.
        """
        listed = [one for one in self._listed() if not one.minimized]
        others = [one for one in listed if not self._stands_for(one, target)]
        rivals = [one for one in others if one.order is not None and one.overlaps(x, y, 1, 1)]
        elsewhere = [_edges(one) for one in others if not one.overlaps(x, y, 1, 1)]
        window = target.window
        screen = self.screen_size()
        for rival in rivals:
            left, top, right, bottom = _edges(rival)
            part = (
                max(left, window.x, 0) - window.x,
                max(top, window.y, 0) - window.y,
                min(right, window.x + window.width, screen[0]) - window.x,
                min(bottom, window.y + window.height, screen[1]) - window.y,
            )
            if not self._shows_window(target, part, elsewhere):
                if rival.pid == target.identity.pid:
                    return "another window of the same program (attach to that one to use it)"
                return f"a window of process {rival.pid}, as far as the screen shows, "
        self._mend_order(target, [one.xid for one in rivals if one.xid])
        return None

    def _shows_window(self, target: OwnedWindow, part: Area, elsewhere: Sequence[Area]) -> bool:
        """Return True once the screen shows a part of the window as the program has painted it."""
        copies = OwnCopies(self._links.connect, target.identity.xid, part)
        pointer: list[Area] = []
        deadline = time.monotonic() + _FOCUS_TIMEOUT_S
        try:
            while self._compared(target, copies, pointer, elsewhere) is None:
                if time.monotonic() >= deadline:
                    return False
        finally:
            copies.close()
        return True

    # --- pixels -----------------------------------------------------------------------------

    def capture(
        self, handle: str, region: tuple[int, int, int, int] | None = None
    ) -> tuple[int, int, bytes]:
        """Return the pixels of the window, or of one part of it.

        The window is brought to the front first. The picture counts only when the window was the
        same, in front and uncovered both before and after, with no change of order in between.
        Selkies 2.3 lists a window before the screen shows it. There the picture must also be equal
        to something that the X server had for the window since the picture was asked for.

        Raises:
            ObservationError: If something covers the window or the desktop does not hold still.
        """
        if self._links.has_labwc:
            return self._capture(handle, region, None)
        copies: list[OwnCopies] = []
        try:
            return self._capture(handle, region, copies)
        finally:
            for one in copies:
                one.close()

    def _capture(
        self,
        handle: str,
        region: tuple[int, int, int, int] | None,
        copies: list[OwnCopies] | None,
    ) -> tuple[int, int, bytes]:
        reason = "the windows of the desktop kept changing places"
        deadline = 0.0 if copies is None else time.monotonic() + _FOCUS_TIMEOUT_S
        pointer: list[Area] = []
        tries = 0
        while tries < _CAPTURE_ATTEMPTS or time.monotonic() < deadline:
            tries += 1
            before = self._require_shown(handle)
            if before is None:
                reason = "the desktop does not show the window at its real place and size"
                break
            window = before.window
            x, y, width, height = self._visible_part(handle, window, region)
            with self._lock, self._asking("taking a picture"):
                cover = self._cover(before, x, y, width, height)
                if cover is not None:
                    raise ObservationError(
                        backend="selkies-wayland",
                        reason=f"covered: {cover} lies on top of the window",
                        handle=handle,
                    )
                server = self._server()
                server.input_focus()  # the count below is then up to date
                changes = server.order_changes
                shot: tuple[int, int, bytes] | None
                if copies is None:
                    shot = self._links.screen.read(x, y, width, height)
                else:
                    left, top = x - window.x, y - window.y
                    part = left, top, left + width, top + height
                    if not copies or copies[-1].part != part:
                        copies.append(OwnCopies(self._links.connect, window.xid, part))
                    shot = self._compared(before, copies[-1], pointer)
                still = self._has_focus(before) and self._shown_in_place(before)
                cover = self._cover(before, x, y, width, height)
                same_order = server.order_changes == changes
            after = self.find(handle)
            place = (window.x, window.y, window.width, window.height)
            now = (after.window.x, after.window.y, after.window.width, after.window.height)
            if still and cover is None and same_order and place == now:
                if shot is not None:
                    return shot
                reason = (
                    "the screen did not show what the program has painted. The window may still be "
                    "opening, its picture may never hold still, or something covers it"
                )
                if any(
                    one.pid == before.identity.pid and one.xid != before.identity.xid
                    for one in self._listed()
                    if not one.minimized and one.overlaps(x, y, width, height)
                ):
                    reason += ", such as another window of the same program"
        raise ObservationError(backend="selkies-wayland", reason=reason, handle=handle)

    def _compared(
        self,
        target: OwnedWindow,
        copies: OwnCopies,
        pointer: list[Area],
        others: Sequence[Area] | None = None,
    ) -> tuple[int, int, bytes] | None:
        """Return a picture that is equal to what the program has painted lately, or None.

        The desktop paints its pointer into every picture. Where that lies, the picture gets the
        window's own pixels.

        Args:
            target: The window.
            copies: Copies of the same part of it, collected since the picture was asked for.
            pointer: Where the pointer lies as the desktop itself says. It is asked at most once
                for a picture, because it answers slowly. The X server may not know it: it hears of
                the pointer only when that moves over one of its windows.
            others: Places on the desktop that belong to something else and are not compared. When
                they are given, something has to be left to compare.
        """
        window = target.window
        left, top, right, bottom = copies.part
        x, y, width, height = window.x + left, window.y + top, right - left, bottom - top
        shot = self._links.screen.read(x, y, width, height)
        if (shot[0], shot[1]) != (width, height):
            return None

        def inside(area: Area | None) -> list[Area]:
            if area is None:
                return []
            cut = max(area[0] - x, 0), max(area[1] - y, 0)
            end = min(area[2] - x, width), min(area[3] - y, height)
            return [(*cut, *end)] if cut[0] < end[0] and cut[1] < end[1] else []

        menus = self._menus(None if others is not None else target.identity.pid, inside)
        for other in others or ():
            menus += inside(other)
        cursor = inside(self._server().cursor_area())
        for again in (False, True):
            if again:
                if not pointer and self._links.pointer_place is not None:
                    px, py = self._links.pointer_place()
                    reach = _LARGEST_CURSOR
                    pointer.append((px - reach, py - reach, px + reach, py + reach))
                cursor = inside(pointer[0]) if pointer else []
                if not cursor:
                    break
            found = find_copy(
                shot[2], copies.newest_first(), width, menus + cursor, others is not None
            )
            if found is not None:
                pixels = shot[2]
                if cursor and not any(_overlap(cursor[0], menu) for menu in menus):
                    pixels = without_pointer(pixels, found, width, cursor[0])
                return width, height, pixels
        return None

    def _menus(self, pid: int | None, inside: Callable[[Area | None], list[Area]]) -> list[Area]:
        """Return where menus and pop-ups lie in a picture, of one program or of all."""
        server = self._server()
        found: list[Area] = []
        for xid in server.tree(server.root)[1]:
            one = server.describe(xid)
            if (
                one is not None
                and one.override_redirect
                and one.viewable
                and pid in (None, one.pid)
            ):
                found += inside((one.x, one.y, one.x + one.width, one.y + one.height))
        return found

    def _visible_part(
        self, handle: str, window: XWindow, region: tuple[int, int, int, int] | None
    ) -> tuple[int, int, int, int]:
        """Return the part to photograph, in desktop pixels."""
        screen_width, screen_height = self.screen_size()
        rx, ry, rw, rh = region if region is not None else (0, 0, window.width, window.height)
        left, top = max(window.x + rx, 0), max(window.y + ry, 0)
        right = min(window.x + rx + rw, window.x + window.width, screen_width)
        bottom = min(window.y + ry + rh, window.y + window.height, screen_height)
        if right <= left or bottom <= top:
            raise ObservationError(
                backend="selkies-wayland",
                reason="outside: that part of the window is not on the desktop",
                handle=handle,
            )
        return left, top, right - left, bottom - top

    # --- input ------------------------------------------------------------------------------

    def holding(self) -> bool:
        """Return True while any key or button is down."""
        with self._lock:
            return any(self._holds.values())

    def _held(self, handle: str) -> _Holds:
        return self._holds.setdefault(handle, _Holds())

    def _refuse_other_holds(self, handle: str) -> None:
        for other, held in self._holds.items():
            if held and other != handle:
                raise SeatBusyError(0.0, reason="another window still has a key or button down")

    def refuse_while_held(self) -> None:
        """Refuse something that moves the focus while a key or button is down.

        Raises:
            SeatBusyError: If any window has a key or button down.
        """
        with self._lock:
            self._refuse_other_holds("")

    def key_map(self) -> KeyMap:
        """Return the key map that the desktop uses now."""
        with self._lock, self._asking("giving its key map"):
            devices = self._input()
            devices.modifiers(self._modifiers())  # makes this keyboard, and its map, the active one
            devices.settle()
            server = self._server()
            return KeyMap(server.min_keycode, server.keyboard())

    def _modifiers(self) -> int:
        bits = 0
        for held in self._holds.values():
            for stroke in held.keys.values():
                bits |= stroke.modifier
        return bits

    @contextlib.contextmanager
    def batch(self, handle: str, operation: str, keys: Sequence[str] = ()) -> Iterator[None]:
        """Run the steps of one action, and tell a refusal from an unfinished delivery.

        Raises:
            InputDeliveryUncertainError: If a step fails after others arrived. The first step's
                refusal passes through as it is, because nothing was sent before it.
        """
        with self._lock:
            if self._witness is not None:  # already inside a batch
                yield
                return
            self.receipt = None
            self._start_count()
            self._pids.clear()
            self._inside.clear()
            held = self._held(handle)
            before = set(held.keys), set(held.buttons)
            try:
                target = self.find(handle)
                self._refuse_other_holds(handle)
                if keys:
                    known = self.key_map()
                    for key in keys:
                        known.find(key)
                with self._asking("getting ready to watch the input"):
                    self._witness = self._links.witness()
                try:
                    yield
                except InputDeliveryUncertainError as exc:
                    if exc.operation == operation and exc.confirmed_steps == self._steps:
                        raise
                    raise InputDeliveryUncertainError(
                        operation, exc.status, exc.reason, handle, self._steps
                    ) from exc
                except (TakeTurnError, *BROKEN_ANSWER) as exc:
                    if self._steps == 0:
                        raise
                    raise InputDeliveryUncertainError(
                        operation,
                        "partial",
                        f"only the first {self._steps} steps arrived: {exc}",
                        handle,
                        self._steps,
                    ) from exc
                if self.receipt is None:
                    self.receipt = self._make_receipt(target)
            except BaseException:
                self._take_back(handle, *before)
                raise
            finally:
                witness, self._witness = self._witness, None
                if witness is not None:
                    witness.close()

    def _make_receipt(self, target: OwnedWindow) -> DeliveryReceipt:
        status, evidence = "delivered", "event_record"
        if not self._steps:
            status, evidence = "nothing_held", "none"
        elif self._by_state or not self._by_record:
            evidence = "server_state"
        if self._elsewhere:
            status = "released_elsewhere"
        only_elsewhere = self._elsewhere and not self._pressed
        return DeliveryReceipt(
            status=status,
            evidence=evidence,
            window=target.identity.handle,
            recipient_pid=None if only_elsewhere else target.identity.pid,
            steps=self._steps,
            released_to=self._released_to,
        )

    def take_receipt(self) -> DeliveryReceipt | None:
        """Return and forget the receipt of the last action."""
        receipt, self.receipt = self.receipt, None
        return receipt

    @contextlib.contextmanager
    def _sending(self, operation: str, handle: str) -> Iterator[None]:
        """Mark the part of an action after which nothing can be called a refusal."""
        try:
            yield
        except InputDeliveryUncertainError:
            self._drop_input()
            raise
        except Exception as exc:
            self._drop_input()
            self._drop_server()
            raise InputDeliveryUncertainError(
                operation, "uncertain", str(exc), handle, self._steps
            ) from exc
        except BaseException:
            self._drop_input()
            raise

    def _owner_of(self, client: int) -> int | None:
        if client not in self._pids:
            self._pids[client] = self._server().client_pid(client)
        return self._pids[client]

    def _reached(self, event: SeenEvent, target: OwnedWindow) -> bool:
        """Return True when an event went to the bound window or to a pop-up of its process."""
        if self._owner_of(event.client_base) != target.identity.pid:
            return False
        if event.window not in self._inside:
            top = self._top_of(event.window)
            # Without a top-level window it has just closed, or the program watches the whole desktop.
            self._inside[event.window] = top is None or self._is_part(top, target)
        return self._inside[event.window]

    def _seen(self) -> list[SeenEvent]:
        """Return the events that nobody has looked at yet."""
        assert self._witness is not None
        kept, self._later = self._later, []
        return kept + list(self._witness.seen())

    def _confirm(
        self,
        operation: str,
        handle: str,
        target: OwnedWindow,
        wanted: tuple[tuple[int, int], ...],
        state: Callable[[], bool],
        strict: bool = True,
        later: tuple[tuple[int, int], ...] = (),
    ) -> None:
        """Wait until the X server is seen handing the event to the owner of the window.

        Args:
            operation: Action that is under way.
            handle: Handle of the window.
            target: The window that must receive the event.
            wanted: Pairs of event type and code that prove the delivery.
            state: Tells whether the server itself shows the effect of the event.
            strict: Whether an event at another window is a misdelivery. A release may go
                elsewhere: the press it belongs to can have closed the window. The receipt says so.
            later: Events to keep for the next confirmation when they come too early for this one.
        """
        assert self._witness is not None
        server = self._server()
        self._pids[target.identity.xid & server.client_mask] = target.identity.pid
        deadline = time.monotonic() + _CONFIRM_TIMEOUT_S
        shown_since: float | None = None
        arrived = False
        up_for_sure = False
        while True:
            finished = arrived or up_for_sure
            for event in self._seen():
                if (event.kind, event.detail) not in wanted and (event.kind, -1) not in wanted:
                    if (event.kind, event.detail) in later:
                        self._later.append(event)
                    continue
                if self._reached(event, target):
                    arrived = True
                    self._by_record |= event.kind != MOTION_NOTIFY
                    continue
                if event.kind == MOTION_NOTIFY:
                    continue
                owner = self._owner_of(event.client_base)
                if strict:
                    got = f"process {owner} instead of process {target.identity.pid}"
                    if owner == target.identity.pid:
                        got = f"another window of process {owner}"
                    raise InputDeliveryUncertainError(
                        operation,
                        "misdelivered",
                        f"the desktop gave it to {got}",
                        handle,
                        self._steps,
                    )
                self._elsewhere, self._released_to = True, owner
            if finished:  # looked once more after the arrival, and nobody else got it too
                self._steps += 1
                self._pressed |= strict
                return
            now = time.monotonic()
            if arrived:
                server.input_focus()  # everything the server did before this has been reported
                continue
            if state():
                if not strict:  # it is up. One more look tells who was told, if anyone was
                    server.input_focus()
                    up_for_sure = True
                    continue
                shown_since = now if shown_since is None else shown_since
                if now - shown_since >= _RECORD_GRACE_S:
                    self._by_state = self._pressed = True
                    self._steps += 1
                    return
            else:
                shown_since = None
            if now >= deadline:
                raise InputDeliveryUncertainError(
                    operation,
                    "uncertain",
                    "the desktop did not show that anyone received it",
                    handle,
                    self._steps,
                )
            time.sleep(_POLL_S)

    # --- keys -------------------------------------------------------------------------------

    def _key_down(self, target: OwnedWindow, handle: str, stroke: KeyStroke, op: str) -> None:
        devices, server = self._input(), self._server()
        self._held(handle).keys[stroke.keycode] = stroke
        devices.key(stroke.evdev, True)
        if stroke.modifier:
            devices.modifiers(self._modifiers())
        devices.settle()
        self._confirm(
            op,
            handle,
            target,
            ((KEY_PRESS, stroke.keycode),),
            lambda: stroke.keycode in server.pressed_keys() and self._has_focus(target),
        )

    def _key_up(self, target: OwnedWindow, handle: str, stroke: KeyStroke, op: str) -> None:
        devices, server = self._input(), self._server()
        self._held(handle).keys.pop(stroke.keycode, None)
        devices.key(stroke.evdev, False)
        if stroke.modifier:
            devices.modifiers(self._modifiers())
        devices.settle()
        self._confirm(
            op,
            handle,
            target,
            ((KEY_RELEASE, stroke.keycode),),
            lambda: stroke.keycode not in server.pressed_keys(),
            strict=False,
        )

    def key(self, handle: str, key: str, action: KeyAction) -> None:
        """Press a key, let go of it, or do both."""
        operation = "key_" + action.value
        with self.batch(handle, operation):
            known = self.key_map()
            stroke = known.find(key)
            held = self._held(handle)
            if action is KeyAction.UP:
                down = held.keys.get(stroke.keycode)
                if down is not None:
                    with self._up_in_any_case(handle, set(held.keys) - {stroke.keycode}, None):
                        target = self.find(handle)
                        self.bring_front(handle)  # so that the release goes where the press went
                        with self._sending(operation, handle):
                            self._key_up(target, handle, down, operation)
                return
            if stroke.keycode in held.keys:
                raise InputRejectedError(key_repr=key, reason="this key is already held down")
            shift: KeyStroke | None = None
            if stroke.shifted and not self._modifiers() & 1:
                shift = known.find("shift")
            target = self._require_front(handle)
            with self._sending(operation, handle):
                if shift is not None:
                    self._key_down(target, handle, shift, operation)
                self._key_down(target, handle, stroke, operation)
                server = self._server()
                if KeyMap(server.min_keycode, server.keyboard()).find(key) != stroke:
                    raise InputDeliveryUncertainError(
                        operation,
                        "uncertain",
                        "the desktop's key map changed, so another character may have arrived",
                        handle,
                        self._steps,
                    )
                if action is KeyAction.PRESS:
                    self._key_up(target, handle, stroke, operation)
                if shift is not None:
                    self._key_up(target, handle, shift, operation)

    # --- pointer ----------------------------------------------------------------------------

    def pointer(
        self,
        handle: str,
        x: int,
        y: int,
        action: PointerAction,
        button: str | None = None,
        scroll: int = 0,
    ) -> None:
        """Move, click, hold or scroll at a point of the window.

        Raises:
            CapabilityUnavailableError: If the desktop cannot hold this button down.
        """
        operation = "pointer_" + action.value
        name = (button or "left").lower()
        codes = [code for known, code in BUTTON_CODES if known == name]
        if not codes:
            raise InputRejectedError(key_repr=name, reason="there is no such pointer button")
        notches = scroll or 1
        if abs(notches) > _MOST_WHEEL_STEPS:
            raise InputRejectedError(key_repr=str(scroll), reason="that is too far to scroll")
        if action is PointerAction.DOWN:
            self.refuse_unholdable(name, operation)
        with self.batch(handle, operation):
            held = self._held(handle)
            if action is PointerAction.UP:
                if name in held.buttons:
                    with self._up_in_any_case(handle, None, set(held.buttons) - {name}):
                        self._pointer_up(handle, x, y, name, codes[0], operation)
                return
            if name in held.buttons and action is not PointerAction.MOVE:
                raise InputRejectedError(key_repr=name, reason="this button is already held down")
            target, place = self._reachable(handle, x, y)
            with self._sending(operation, handle):
                self._move(target, handle, place, operation)
                if action is PointerAction.SCROLL:
                    self._scroll(target, handle, notches, operation)
                elif action is not PointerAction.MOVE:
                    rounds = 2 if action is PointerAction.DOUBLE_CLICK else 1
                    for _ in range(rounds):
                        if not self._can_hold(name):
                            self._whole_click(target, handle, name, codes[0], operation)
                            continue
                        self._button(target, handle, name, codes[0], True, operation)
                        if action is not PointerAction.DOWN:
                            self._button(target, handle, name, codes[0], False, operation)

    @contextlib.contextmanager
    def _up_in_any_case(
        self, handle: str, keys: set[int] | None, buttons: set[str] | None
    ) -> Iterator[None]:
        """Let go even when a release fails on the way. Only the given ones stay down."""
        try:
            yield
        except BaseException:
            held = self._held(handle)
            self._take_back(
                handle,
                set(held.keys) if keys is None else keys,
                set(held.buttons) if buttons is None else buttons,
            )
            raise

    def pointer_point(self, handle: str) -> tuple[int, int]:
        """Return where the pointer is, counted from the corner of the window."""
        with self._lock, self._asking("looking for the pointer"):
            window = self.find(handle).window
            _child, x, y, _mask = self._server().pointer()
            return x - window.x, y - window.y

    def _reachable(self, handle: str, x: int, y: int) -> tuple[OwnedWindow, tuple[int, int]]:
        """Return the window in front, and the place of one of its points on the desktop.

        Raises:
            InputRejectedError: If the point is outside the window or something covers it.
        """
        target = self._require_shown(handle)
        if target is None:
            raise InputRejectedError(
                key_repr=f"({x}, {y})",
                reason="the desktop does not show the window at its real place and size",
            )
        window = target.window
        place = window.x + x, window.y + y
        screen = self.screen_size()
        if not (0 <= x < window.width and 0 <= y < window.height) or not (
            0 <= place[0] < screen[0] and 0 <= place[1] < screen[1]
        ):
            raise InputRejectedError(
                key_repr=f"({x}, {y})", reason="the point is outside the visible window"
            )
        with self._asking("looking for what lies on top"):
            cover = self._cover(target, place[0], place[1], 1, 1)
            if cover is None and not self._links.has_labwc and not self._held(handle).buttons:
                cover = self._cover_on_screen(target, *place)
        if cover is not None:
            raise InputRejectedError(
                key_repr=f"({x}, {y})", reason=f"{cover} lies on top of this point"
            )
        return target, place

    def _pointer_up(self, handle: str, x: int, y: int, name: str, code: int, op: str) -> None:
        """Let go of a button at a point. If the point cannot be reached, let go all the same.

        A button that stays down would drag things about, and keep every other session waiting.
        """
        target = self.find(handle)
        window, refused = target.window, None
        with self._asking("looking for the pointer"):
            there = self._server().pointer()[1:3] == (window.x + x, window.y + y)
        if not there:
            try:
                target, place = self._reachable(handle, x, y)
            except TakeTurnError as exc:
                refused = exc
            else:
                with self._sending(op, handle):
                    self._move(target, handle, place, op)
        with self._sending(op, handle):
            self._button(target, handle, name, code, False, op)
        if refused is not None:
            raise InputDeliveryUncertainError(
                op,
                "partial",
                f"the button was let go where the pointer was, not at ({x}, {y}): {refused}",
                handle,
                self._steps,
            ) from refused

    def _pointer_is_over(self, target: OwnedWindow) -> bool:
        child = self._server().pointer()[0]
        return child not in (0, 1) and self._is_part(child, target)

    def _pointer_is_at(self, target: OwnedWindow, place: tuple[int, int]) -> bool:
        return self._server().pointer()[1:3] == place and self._pointer_is_over(target)

    def _move(
        self, target: OwnedWindow, handle: str, place: tuple[int, int], operation: str
    ) -> None:
        """Move the pointer, and wait until the X server has it over the window."""
        devices = self._input()
        steps = [place]
        if self._server().pointer()[1:3] == place:
            # The server may only remember this place from before. Coming from next to it shows
            # that the pointer is really over the window.
            window = target.window
            aside = 1 if place[0] + 1 < window.x + window.width else -1
            steps.insert(0, (place[0] + aside, place[1]))
        for one in steps:
            devices.move(*one)
            devices.settle()
            deadline = time.monotonic() + _CONFIRM_TIMEOUT_S
            while not self._pointer_is_at(target, one):
                if time.monotonic() >= deadline:
                    raise InputDeliveryUncertainError(
                        operation,
                        "uncertain",
                        "the pointer did not arrive over the window; no button was pressed there",
                        handle,
                        self._steps,
                    )
                time.sleep(_POLL_S)
        changed = self._what_changed(target)
        if changed is not None:
            raise InputDeliveryUncertainError(
                operation,
                "uncertain",
                f"{changed} while the pointer moved to it; no button was pressed there",
                handle,
                self._steps,
            )
        self._steps += 1

    def _what_changed(self, target: OwnedWindow) -> str | None:
        """Return why the window is not ready for a click any more, or None when it is."""
        if not self._shown_in_place(target):
            now = self._server().describe(target.identity.xid)
            if now is None:
                return "the window went away"
            focused = self._in_focus()
            if focused is None or not self._stands_for(focused, target):
                whom = "no window" if focused is None else f"process {focused.pid}"
                return f"the desktop gave the focus to {whom}"
            there = (focused.x, focused.y, focused.width, focused.height)
            return (
                f"the window changed: it is at {(now.x, now.y, now.width, now.height)} for the X "
                f"server and at {there} on the desktop"
            )
        if not self._has_focus(target):
            server = self._server()
            focus, active = server.input_focus(), server.active_window()
            return (
                f"the window changed: the X server gave the focus to {focus:#x} (process "
                f"{server.client_pid(focus)}), and the active window was {active:#x}"
            )
        return None

    def _button(
        self, target: OwnedWindow, handle: str, name: str, code: int, down: bool, operation: str
    ) -> None:
        devices, server = self._input(), self._server()
        number, bit = next((n, b) for known, n, b in _X_BUTTONS if known == name)
        held = self._held(handle).buttons
        if down:
            held[name] = (code, number)
        else:
            held.pop(name, None)
        devices.button(code, down)
        devices.settle()

        def shown() -> bool:
            mask = server.pointer()[3]
            if not down:
                return not mask & bit
            return bool(mask & bit) and self._pointer_is_over(target)

        self._confirm(
            operation,
            handle,
            target,
            ((BUTTON_PRESS if down else BUTTON_RELEASE, number),),
            shown,
            strict=down,
        )

    def _can_hold(self, name: str) -> bool:
        return self._links.has_labwc or name in HOLDABLE_BUTTONS

    def refuse_unholdable(self, name: str, operation: str) -> None:
        """Refuse to hold a button that this desktop can only click with.

        Raises:
            CapabilityUnavailableError: If it is such a button. Nothing was sent.
        """
        if self._can_hold(name):
            return
        error = CapabilityUnavailableError(
            capability=f"hold_{name}_button",
            platform="linux",
            backend="selkies-wayland",
            operation=operation,
            verdict="NEGATIVE_RESULT",
            evidence=UNHOLDABLE_REASON,
        )
        error.recovery_hint = UNHOLDABLE_RECOVERY
        raise error

    def _whole_click(
        self, target: OwnedWindow, handle: str, name: str, code: int, operation: str
    ) -> None:
        """Click with a button that the desktop presses and lets go of by itself.

        The button is up again before anyone can ask for it, so only a seen event proves the press.
        """
        server = self._server()
        number, bit = next((n, b) for known, n, b in _X_BUTTONS if known == name)
        release = ((BUTTON_RELEASE, number),)
        self._input().click(code)
        press = ((BUTTON_PRESS, number),)
        self._confirm(operation, handle, target, press, lambda: False, later=release)
        self._confirm(
            operation, handle, target, release, lambda: not server.pointer()[3] & bit, strict=False
        )

    def _scroll(self, target: OwnedWindow, handle: str, notches: int, operation: str) -> None:
        devices = self._input()
        step, number = (1, _WHEEL_UP) if notches > 0 else (-1, _WHEEL_DOWN)
        place = self._server().pointer()[1:3]
        self._seen()  # the moves on the way here prove no scrolling
        for _ in range(abs(notches)):
            devices.scroll(step)
            devices.settle()
            self._confirm(
                operation,
                handle,
                target,
                ((BUTTON_PRESS, number), (MOTION_NOTIFY, -1)),
                lambda: self._pointer_is_at(target, place),
            )

    # --- letting go -------------------------------------------------------------------------

    def let_go(self, handle: str) -> None:
        """Let go of every key and button that is down for a window. Never raises."""
        with self._lock:
            self._take_back(handle, set(), set())

    def _take_back(self, handle: str, keys: set[int], buttons: set[str]) -> None:
        """Let go of what is down for a window, except the given keys and buttons."""
        held = self._holds.get(handle)
        if held is None:
            return
        loose_buttons = [held.buttons.pop(name) for name in set(held.buttons) - buttons]
        loose_keys = [held.keys.pop(code) for code in list(held.keys)[::-1] if code not in keys]
        if not held:
            del self._holds[handle]
        if not loose_buttons and not loose_keys:
            return
        try:
            devices = self._input()
            for code, _number in loose_buttons:
                devices.button(code, False)
            for stroke in loose_keys:
                devices.key(stroke.evdev, False)
            devices.modifiers(self._modifiers())
            devices.settle()
        except BROKEN_ANSWER:
            self._drop_input()


__all__ = [
    "DEFAULT_RUNTIME_DIR",
    "SHIFT_KEYSYM",
    "UNHOLDABLE_REASON",
    "UNHOLDABLE_RECOVERY",
    "DesktopLinks",
    "DesktopPaths",
    "DesktopUnavailableError",
    "OwnedWindow",
    "SelkiesDesktop",
    "WindowIdentity",
    "find_desktop",
    "find_marker",
    "parse_handle",
    "read_process_start",
    "real_links",
    "xwayland_env",
]
