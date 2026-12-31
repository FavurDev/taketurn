"""Small X11 wire client for the Selkies backend: who owns a window, and who received an event.

The Selkies adapter used to start ``xwininfo``, ``xprop`` and ``xdotool`` for every question. This
module speaks the X11 protocol to the desktop's Xwayland itself, over its local socket, so the
backend starts no helper process at all and every wait has a deadline.

Two things here are the server's own knowledge and not a claim of the program under test:

- :meth:`XConnection.client_pid` asks the X-Resource extension, which reads the process id from the
  client's socket. ``_NET_WM_PID`` is only a property that a program writes about itself.
- :class:`EventWitness` uses the RECORD extension to see which client the server handed a key or
  button event to. That is how a delivery is confirmed instead of assumed.

Stdlib only. Nothing connects at import time.
"""

from __future__ import annotations

import os
import select
import socket
import struct
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from taketurn.window.adapters.selkies_ipc import open_local_socket

DEFAULT_REPLY_TIMEOUT_S: float = 5.0

# Event types of the core protocol, and the generic event that XInput2 uses.
KEY_PRESS = 2
KEY_RELEASE = 3
BUTTON_PRESS = 4
BUTTON_RELEASE = 5
MOTION_NOTIFY = 6
_PROPERTY_NOTIFY = 28
GENERIC_EVENT = 35

_IS_VIEWABLE = 2
_EVENT_MASK_VALUE = 0x800
_PROPERTY_CHANGE_MASK = 0x400000
_ANY_PROPERTY_TYPE = 0
_OVERRIDE_REDIRECT = 0x200
_SIBLING_AND_STACK_MODE = 0x60
_BELOW = 1
_XRES_LOCAL_CLIENT_PID_MASK = 2
_RECORD_FROM_SERVER = 0
_RECORD_ALL_CLIENTS = 3
_RECORD_START_OF_DATA = 4
_SUBSTRUCTURE_REDIRECT_AND_NOTIFY = 0x180000
_ACTIVATE_SOURCE_PAGER = 2


class XProtocolError(OSError):
    """The X server refused a request, answered nonsense, or went away."""


def _pad(length: int) -> int:
    return (4 - length % 4) % 4


@dataclass(frozen=True)
class XWindow:
    """One top-level window as the X server describes it."""

    xid: int
    title: str
    wm_class: str
    pid: int | None
    x: int
    y: int
    width: int
    height: int
    viewable: bool
    override_redirect: bool


@dataclass(frozen=True)
class SeenEvent:
    """One key, button or motion event that the server handed to a client."""

    client_base: int
    kind: int
    detail: int
    window: int


def _read_authority(display_number: str) -> tuple[bytes, bytes]:
    """Return the local cookie for a display from the Xauthority file, or empty strings."""
    path = os.environ.get("XAUTHORITY") or str(Path.home() / ".Xauthority")
    try:
        raw = Path(path).read_bytes()
    except (OSError, RuntimeError):
        return b"", b""
    offset = 0
    while offset + 2 <= len(raw):
        offset += 2
        fields: list[bytes] = []
        for _ in range(4):
            if offset + 2 > len(raw):
                return b"", b""
            (size,) = struct.unpack_from(">H", raw, offset)
            fields.append(raw[offset + 2 : offset + 2 + size])
            offset += 2 + size
        _address, number, name, data = fields
        if number.decode("ascii", "replace") in ("", display_number):
            return name, data
    return b"", b""


def parse_display(display: str) -> str:
    """Return the display number of a local display name such as ``:0`` or ``:0.0``.

    Raises:
        ValueError: If the name is not a local display. A display on another host is refused.
    """
    host, sep, rest = display.partition(":")
    number = rest.split(".", 1)[0]
    if not sep or host not in ("", "unix") or not number.isdigit():
        raise ValueError(f"not a local X display: {display!r}")
    return number


class XConnection:
    """One blocking connection to a local X server. Every reply has a deadline.

    Args:
        display: Local display name, for example ``":0"``.
        timeout_s: Longest wait for one reply.
        sock: An already connected socket, for tests.
    """

    def __init__(
        self,
        display: str = ":0",
        timeout_s: float = DEFAULT_REPLY_TIMEOUT_S,
        sock: socket.socket | None = None,
    ) -> None:
        self.display = display
        self._timeout_s = timeout_s
        self._lock = threading.RLock()
        self._buffer = bytearray()
        self._sequence = 0
        self._atoms: dict[str, int] = {}
        self._majors: dict[str, int] = {}
        self._watched: frozenset[int] = frozenset()
        self.order_changes = 0
        self._knows_cursor = False
        if sock is None:
            number = parse_display(display)
            sock = open_local_socket(f"/tmp/.X11-unix/X{number}", timeout_s)
            auth = _read_authority(number)
        else:
            sock.settimeout(timeout_s)
            auth = (b"", b"")
        self._sock = sock
        try:
            self._handshake(*auth)
        except BaseException:
            sock.close()
            raise

    # --- wire -------------------------------------------------------------------------------

    def _handshake(self, auth_name: bytes, auth_data: bytes) -> None:
        self._sock.sendall(
            struct.pack("<BxHHHHxx", 0x6C, 11, 0, len(auth_name), len(auth_data))
            + auth_name
            + bytes(_pad(len(auth_name)))
            + auth_data
            + bytes(_pad(len(auth_data)))
        )
        deadline = time.monotonic() + self._timeout_s
        status, reason_len, _major, _minor, words = struct.unpack("<BBHHH", self._take(8, deadline))
        body = self._take(words * 4, deadline)
        if status != 1:
            reason = body[:reason_len].decode("latin-1", "replace").strip()
            raise XProtocolError(f"X server {self.display} refused the connection: {reason}")
        _release, id_base, id_mask, _motion, vendor_len, _max_request = struct.unpack_from(
            "<IIIIHH", body, 0
        )
        self.min_keycode, self.max_keycode = body[26], body[27]
        screens, formats = body[20], body[21]
        if screens < 1:
            raise XProtocolError(f"X server {self.display} has no screen")
        offset = 32 + vendor_len + _pad(vendor_len) + 8 * formats
        self.root, _colormap, _white, _black, _mask, self.width, self.height = struct.unpack_from(
            "<IIIIIHH", body, offset
        )
        self._id_base = id_base
        self._id_step = id_mask & -id_mask
        self._id_next = id_base
        self.client_mask = ~id_mask & 0xFFFFFFFF

    def _take(self, size: int, deadline: float) -> bytes:
        """Read exactly ``size`` bytes before ``deadline``."""
        while len(self._buffer) < size:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"X server {self.display} did not answer in time")
            self._sock.settimeout(left)
            chunk = self._sock.recv(65536)
            if not chunk:
                raise XProtocolError(f"X server {self.display} closed the connection")
            self._buffer += chunk
        data = bytes(self._buffer[:size])
        del self._buffer[:size]
        return data

    def new_id(self) -> int:
        """Return a fresh resource id of this connection."""
        with self._lock:
            self._id_next += self._id_step
            return int(self._id_next)

    def _send(self, opcode: int, data: int, body: bytes) -> int:
        length = 1 + (len(body) + _pad(len(body))) // 4
        self._sock.settimeout(self._timeout_s)
        self._sock.sendall(
            struct.pack("<BBH", opcode, data, length) + body + bytes(_pad(len(body)))
        )
        self._sequence = (self._sequence + 1) & 0xFFFF
        return self._sequence

    def _reply(self, sequence: int) -> bytes:
        """Return the reply to one request, skipping events and older answers."""
        deadline = time.monotonic() + self._timeout_s
        while True:
            head = self._take(32, deadline)
            kind = head[0] & 0x7F
            (number,) = struct.unpack_from("<H", head, 2)
            if kind == _PROPERTY_NOTIFY:
                self._note_property(head)
            elif kind == 1 or kind == GENERIC_EVENT:
                (words,) = struct.unpack_from("<I", head, 4)
                rest = self._take(words * 4, deadline)
                if kind == 1 and number == sequence:
                    return head + rest
            elif kind == 0 and number == sequence:
                raise XProtocolError(
                    f"X error {head[1]} for request {head[10]}.{struct.unpack_from('<H', head, 8)[0]}"
                )

    def _note_property(self, event: bytes) -> None:
        window, atom = struct.unpack_from("<II", event, 4)
        if window == self.root and atom in self._watched:
            self.order_changes += 1

    def watch_order(self) -> None:
        """Count in ``order_changes`` each time that the active window or the stacking changes.

        The count is up to date after any question, because the server answers in order.
        """
        self._watched = frozenset(
            self.atom(name) for name in ("_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING")
        )
        self.send(2, 0, struct.pack("<III", self.root, _EVENT_MASK_VALUE, _PROPERTY_CHANGE_MASK))

    def request(self, opcode: int, data: int, body: bytes) -> bytes:
        """Send one request and return its whole reply."""
        with self._lock:
            return self._reply(self._send(opcode, data, body))

    def send(self, opcode: int, data: int, body: bytes) -> None:
        """Send one request that has no reply, and wait until the server has handled it."""
        self.send_all((opcode, data, body))

    def send_all(self, *requests: tuple[int, int, bytes]) -> None:
        """Send requests that have no reply, and wait until the server has handled them all.

        Raises:
            XProtocolError: If the server refused one of them. It has handled the others.
        """
        with self._lock:
            sequences = {self._send(*one): one[0] for one in requests}
            refused = ""
            sync = self._send(43, 0, b"")  # GetInputFocus, as every X program syncs
            deadline = time.monotonic() + self._timeout_s
            while True:
                head = self._take(32, deadline)
                (number,) = struct.unpack_from("<H", head, 2)
                kind = head[0] & 0x7F
                if kind == _PROPERTY_NOTIFY:
                    self._note_property(head)
                elif kind == GENERIC_EVENT:
                    self._take(struct.unpack_from("<I", head, 4)[0] * 4, deadline)
                elif kind == 0 and number in sequences:
                    refused = refused or f"X error {head[1]} for request {sequences[number]}"
                elif kind == 1 and number == sync:
                    if refused:
                        raise XProtocolError(refused)
                    return

    def close(self) -> None:
        """Close the connection. Safe to call twice."""
        try:
            self._sock.close()
        except OSError:
            pass

    def __del__(self) -> None:
        sock = getattr(self, "_sock", None)
        if sock is not None:
            sock.close()

    # --- core questions ---------------------------------------------------------------------

    def atom(self, name: str) -> int:
        """Return the number of an atom."""
        with self._lock:
            known = self._atoms.get(name)
            if known is None:
                raw = name.encode("ascii")
                reply = self.request(16, 0, struct.pack("<Hxx", len(raw)) + raw)
                (known,) = struct.unpack_from("<I", reply, 8)
                self._atoms[name] = known
            return known

    def extension(self, name: str) -> int | None:
        """Return the major opcode of an extension, or None when the server lacks it."""
        with self._lock:
            known = self._majors.get(name)
            if known is None:
                raw = name.encode("ascii")
                reply = self.request(98, 0, struct.pack("<Hxx", len(raw)) + raw)
                known = reply[9] if reply[8] else -1
                self._majors[name] = known
            return None if known < 0 else known

    def _property(self, window: int, name: str) -> bytes:
        reply = self.request(
            20, 0, struct.pack("<IIIII", window, self.atom(name), _ANY_PROPERTY_TYPE, 0, 65536)
        )
        width = reply[1] // 8
        (count,) = struct.unpack_from("<I", reply, 16)
        return reply[32 : 32 + count * width]

    def _window_list(self, name: str) -> list[int]:
        raw = self._property(self.root, name)
        # A desktop can name a window twice while it opens, and leave it like that.
        return list(
            dict.fromkeys(one for (one,) in struct.iter_unpack("<I", raw[: len(raw) // 4 * 4]))
        )

    def client_list(self) -> list[int]:
        """Return the windows that the window manager manages, lowest first."""
        return self._window_list("_NET_CLIENT_LIST_STACKING") or self._window_list(
            "_NET_CLIENT_LIST"
        )

    def client_order(self) -> list[int]:
        """Return the windows that the window manager manages, in the order they were opened."""
        return self._window_list("_NET_CLIENT_LIST")

    def image(self, window: int, x: int, y: int, width: int, height: int) -> tuple[bytes, bool]:
        """Return the server's own copy of a part of a window, whatever the screen shows.

        Returns:
            The pixels as BGRA, and whether the window can be see-through.

        Raises:
            XProtocolError: If the window is hidden or gone, or has no such part or pixel format.
        """
        reply = self.request(73, 2, struct.pack("<IhhHHI", window, x, y, width, height, 0xFFFFFFFF))
        size = width * height * 4
        if reply[1] not in (24, 32) or len(reply) < 32 + size:
            raise XProtocolError(f"the window has {reply[1]} bits per pixel")
        return reply[32 : 32 + size], reply[1] == 32

    def cursor_area(self) -> tuple[int, int, int, int] | None:
        """Return left, top, right and bottom of the pointer's picture, or None if unknown."""
        major = self.extension("XFIXES")
        if major is None:
            return None
        if not self._knows_cursor:
            self.request(major, 0, struct.pack("<II", 5, 0))  # the server wants to hear a version
            self._knows_cursor = True
        reply = self.request(major, 4, b"")
        x, y, width, height, hot_x, hot_y = struct.unpack_from("<hhHHHH", reply, 8)
        return x - hot_x, y - hot_y, x - hot_x + width, y - hot_y + height

    def active_window(self) -> int:
        """Return the window that the window manager calls active, or 0."""
        found = self._window_list("_NET_ACTIVE_WINDOW")
        return found[0] if found else 0

    def input_focus(self) -> int:
        """Return the window that gets the keys of the X server, or 0 or 1 for none and root."""
        return int(struct.unpack_from("<I", self.request(43, 0, b""), 8)[0])

    def tree(self, window: int) -> tuple[int, list[int]]:
        """Return the parent and the children of a window, lowest child first."""
        reply = self.request(15, 0, struct.pack("<I", window))
        _root, parent, count = struct.unpack_from("<IIH", reply, 8)
        return parent, list(struct.unpack_from(f"<{count}I", reply, 32))

    def pointer(self) -> tuple[int, int, int, int]:
        """Return the top-level window under the pointer, its place, and the held buttons."""
        reply = self.request(38, 0, struct.pack("<I", self.root))
        _root, child, x, y, _wx, _wy, mask = struct.unpack_from("<IIhhhhH", reply, 8)
        return child, x, y, mask

    def pressed_keys(self) -> frozenset[int]:
        """Return the keycodes that the server holds down."""
        reply = self.request(44, 0, b"")
        return frozenset(
            index * 8 + bit
            for index, byte in enumerate(reply[8:40])
            for bit in range(8)
            if byte >> bit & 1
        )

    def keyboard(self) -> list[tuple[int, ...]]:
        """Return the keysyms of each keycode, starting with ``min_keycode``."""
        count = self.max_keycode - self.min_keycode + 1
        reply = self.request(101, 0, struct.pack("<BBxx", self.min_keycode, count))
        per = reply[1]
        flat = struct.unpack_from(f"<{per * count}I", reply, 32)
        return [flat[start : start + per] for start in range(0, len(flat), per)]

    def describe(self, window: int) -> XWindow | None:
        """Return one top-level window, or None when it is gone."""
        try:
            attributes = self.request(3, 0, struct.pack("<I", window))
            geometry = self.request(14, 0, struct.pack("<I", window))
            place = self.request(40, 0, struct.pack("<IIhh", window, self.root, 0, 0))
            title = self._property(window, "_NET_WM_NAME") or self._property(window, "WM_NAME")
            class_parts = self._property(window, "WM_CLASS").split(b"\0")
        except XProtocolError:
            return None
        width, height = struct.unpack_from("<HH", geometry, 16)
        x, y = struct.unpack_from("<hh", place, 12)
        names = [part.decode("utf-8", "replace") for part in class_parts if part]
        return XWindow(
            xid=window,
            title=title.decode("utf-8", "replace"),
            wm_class=names[-1] if names else "",
            pid=self.client_pid(window),
            x=x,
            y=y,
            width=width,
            height=height,
            viewable=attributes[26] == _IS_VIEWABLE,
            override_redirect=bool(attributes[27]),
        )

    def client_pid(self, resource: int) -> int | None:
        """Return the process id behind a window, as the server read it from the socket."""
        major = self.extension("X-Resource")
        if major is None:
            return None
        try:
            reply = self.request(
                major, 4, struct.pack("<III", 1, resource, _XRES_LOCAL_CLIENT_PID_MASK)
            )
        except XProtocolError:
            return None
        (count,) = struct.unpack_from("<I", reply, 8)
        offset = 32
        for _ in range(count):
            _client, mask, size = struct.unpack_from("<III", reply, offset)
            if mask & _XRES_LOCAL_CLIENT_PID_MASK and size >= 4:
                (pid,) = struct.unpack_from("<I", reply, offset + 12)
                return int(pid) or None
            offset += 12 + size
        return None

    def activate(self, window: int) -> None:
        """Ask the window manager to raise and focus a window."""
        event = struct.pack(
            "<BBHIIIIIII",
            33,
            32,
            0,
            window,
            self.atom("_NET_ACTIVE_WINDOW"),
            _ACTIVATE_SOURCE_PAGER,
            0,
            0,
            0,
            0,
        )
        self.send(25, 0, struct.pack("<II", self.root, _SUBSTRUCTURE_REDIRECT_AND_NOTIFY) + event)

    def takes_focus(self, window: int) -> bool:
        """Return False for a window that wants to take the focus by itself (WM_HINTS)."""
        hints = self._property(window, "WM_HINTS")
        if len(hints) < 8:
            return True
        flags, wanted = struct.unpack_from("<II", hints)
        return not flags & 1 or bool(wanted)

    def set_input_focus(self, window: int) -> None:
        """Give the keys of the X server to a window."""
        self.send(42, 1, struct.pack("<II", window, 0))

    def put_below(self, window: int, other: int) -> None:
        """Put a top-level window right below another one, without asking the window manager.

        The server hands such a request to the window manager, unless the window is marked as one
        that it does not manage. So the window has that mark while the request is handled.
        """
        mark = struct.pack("<II", window, _OVERRIDE_REDIRECT)
        self.send_all(
            (2, 0, mark + struct.pack("<I", 1)),
            (12, 0, struct.pack("<IHxxII", window, _SIBLING_AND_STACK_MODE, other, _BELOW)),
            (2, 0, mark + struct.pack("<I", 0)),
        )


class EventWitness:
    """Sees which client the X server hands each key, button and motion event to.

    It holds two connections, as the RECORD extension needs: one that controls the context and one
    that the server streams into. It keeps codes and window ids for as long as one action takes,
    and never writes them anywhere.
    """

    def __init__(self, display: str = ":0", timeout_s: float = DEFAULT_REPLY_TIMEOUT_S) -> None:
        self._control = XConnection(display, timeout_s)
        try:
            self._data = XConnection(display, timeout_s)
        except BaseException:
            self._control.close()
            raise
        try:
            self._start()
        except BaseException:
            self.close()
            raise

    def _start(self) -> None:
        major = self._control.extension("RECORD")
        data_major = self._data.extension("RECORD")
        if major is None or data_major is None:
            raise XProtocolError("the X server has no RECORD extension")
        self._control.request(major, 0, struct.pack("<HH", 1, 13))
        self._context = self._control.new_id()
        # Two ranges of delivered events: keys to motion, and the generic event of XInput2.
        ranges = b"".join(
            struct.pack("<BBBBBBHHBBHHBBBBBBBB", *([0] * 12), first, last, 0, 0, 0, 0, 0, 0)
            for first, last in ((KEY_PRESS, MOTION_NOTIFY), (GENERIC_EVENT, GENERIC_EVENT))
        )
        self._control.send(
            major,
            1,
            struct.pack("<IBxxxIII", self._context, 0, 1, 2, _RECORD_ALL_CLIENTS) + ranges,
        )
        with self._data._lock:
            self._stream = self._data._send(data_major, 5, struct.pack("<I", self._context))
        deadline = time.monotonic() + self._data._timeout_s
        while True:  # the first answer says that the server is watching
            packet = self._packet(deadline)
            if packet is not None and packet[0] == _RECORD_START_OF_DATA:
                return

    def _packet(self, deadline: float) -> tuple[int, int, bytes] | None:
        """Read one message of the stream. None stands for an event that is no part of it."""
        head = self._data._take(32, deadline)
        kind = head[0] & 0x7F
        if kind == 0:
            raise XProtocolError(f"X error {head[1]} while watching events")
        (words,) = struct.unpack_from("<I", head, 4)
        if kind == GENERIC_EVENT:
            self._data._take(words * 4, deadline)
        if kind != 1:  # such as MappingNotify, which the server sends to every client
            return None
        payload = self._data._take(words * 4, deadline)
        (base,) = struct.unpack_from("<I", head, 12)
        return head[1], base, payload

    def _waiting(self) -> bool:
        if len(self._data._buffer) >= 32:
            return True
        return bool(select.select([self._data._sock], [], [], 0)[0])

    def seen(self) -> Iterator[SeenEvent]:
        """Yield the events that have arrived since the last call, without waiting for more."""
        while self._waiting():
            packet = self._packet(time.monotonic() + self._data._timeout_s)
            if packet is None or packet[0] != _RECORD_FROM_SERVER:
                continue
            _category, base, payload = packet
            for start in range(0, len(payload) - 31, 32):
                event = payload[start : start + 32]
                kind = event[0] & 0x7F
                if KEY_PRESS <= kind <= MOTION_NOTIFY:
                    yield SeenEvent(base, kind, event[1], struct.unpack_from("<I", event, 12)[0])
                elif kind == GENERIC_EVENT:
                    (sub,) = struct.unpack_from("<H", event, 8)
                    if KEY_PRESS <= sub <= MOTION_NOTIFY:
                        detail, _root, window = struct.unpack_from("<III", event, 16)
                        yield SeenEvent(base, sub, detail, window)

    def close(self) -> None:
        """Stop watching and close both connections. Safe to call twice."""
        self._data.close()
        self._control.close()
