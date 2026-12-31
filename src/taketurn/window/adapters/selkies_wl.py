"""Virtual keyboard and pointer on the seat of the Selkies desktop, over the Wayland socket.

Selkies puts its own input into the desktop's compositor (``labwc``, on ``wayland-0``) through the
virtual keyboard and virtual pointer protocols. This module uses the same two. The Computer Use API
cannot press a key and let go of it later, answers ``ok`` for a key that does not exist, and gives
no sign of when the desktop has handled an action. Here a key goes down and up when it is told to,
and :meth:`VirtualInput.settle` returns once the compositor has handled everything before it.

The devices belong to the connection. When it closes, or when this process dies, the compositor
removes them and lets go of every key and button that was still down.

:class:`ScreenReader` reads pixels from the same compositor. A picture asked for after a window came
to the front shows that window, because one program did both; the Computer Use API photographs the
desktop one compositor further out, where the picture can still be the one from before.

Stdlib only. Nothing connects at import time.
"""

from __future__ import annotations

import os
import socket
import struct
import sys
import time
from collections.abc import Callable

from taketurn.window.adapters.linux_calls import memory_file
from taketurn.window.adapters.selkies_ipc import open_local_socket

DEFAULT_WAYLAND_TIMEOUT_S: float = 5.0
# A desktop that nobody looks at paints only a few times a second, and now and then waits longer.
DEFAULT_PICTURE_TIMEOUT_S: float = 20.0

SEAT = "wl_seat"
VIRTUAL_KEYBOARD = "zwp_virtual_keyboard_manager_v1"
VIRTUAL_POINTER = "zwlr_virtual_pointer_manager_v1"
SCREENCOPY = "zwlr_screencopy_manager_v1"
# What newer desktops offer in place of the one above.
CAPTURE = "ext_image_copy_capture_manager_v1"
CAPTURE_SOURCE = "ext_output_image_capture_source_manager_v1"

# Linux input codes of the pointer buttons.
BUTTON_CODES: tuple[tuple[str, int], ...] = (("left", 0x110), ("right", 0x111), ("middle", 0x112))

_VERTICAL = 0
_KEYMAP_XKB_V1 = 1
_AXIS_SOURCE_WHEEL = 0
_WHEEL_STEP = 15 * 256  # one notch, as a 24.8 fixed point number

# Pixel formats of wl_shm, by the order of their bytes in memory.
_SHM_BGR_FORMATS = (0, 1)  # ARGB8888 and XRGB8888
_SHM_RGB_FORMATS = (0x34324241, 0x34324258)  # ABGR8888 and XBGR8888
_FRAME_Y_INVERT = 1


class WaylandError(OSError):
    """The compositor refused a request, lacks a protocol, or went away."""


def _text(value: str) -> bytes:
    raw = value.encode("utf-8") + b"\0"
    return struct.pack("<I", len(raw)) + raw + bytes((4 - len(raw) % 4) % 4)


def _send_with_file(sock: socket.socket, message: bytes, fd: int) -> None:
    if sys.platform == "win32":
        raise WaylandError("this system cannot send files over a socket")
    socket.send_fds(sock, [message], [fd])


def _receive(sock: socket.socket) -> tuple[bytes, list[int]]:
    if sys.platform == "win32":
        raise WaylandError("this system cannot receive files over a socket")
    data, fds, _flags, _address = socket.recv_fds(sock, 65536, 8)
    return data, fds


def _read_file(fd: int, size: int) -> bytes:
    if sys.platform == "win32":
        raise WaylandError("this system cannot read a file at a place")
    return os.pread(fd, size, 0)


def default_keymap() -> tuple[int, bytes]:
    """Return a keymap for a seat that has no keyboard at the moment.

    That happens each time the last virtual keyboard has gone. The compositor reads the parts from
    the system's own keyboard files.
    """
    layout = os.environ.get("XKB_DEFAULT_LAYOUT", "").split(",")[0].strip()
    if not layout.isalpha():
        layout = "us"
    text = (
        "xkb_keymap {\n"
        '  xkb_keycodes { include "evdev+aliases(qwerty)" };\n'
        '  xkb_types { include "complete" };\n'
        '  xkb_compat { include "complete" };\n'
        f'  xkb_symbols {{ include "pc+{layout}+inet(evdev)" }};\n'
        "};\n"
    )
    return _KEYMAP_XKB_V1, text.encode("ascii") + b"\0"


class WaylandConnection:
    """The part of a Wayland client that finds globals, sends requests and waits for them."""

    def __init__(
        self,
        path: str,
        timeout_s: float = DEFAULT_WAYLAND_TIMEOUT_S,
        sock: socket.socket | None = None,
    ) -> None:
        self._timeout_s = timeout_s
        self._owner = os.getpid()
        self._next_id = 1
        self._buffer = bytearray()
        self._fds: list[int] = []
        self._handlers: dict[int, Callable[[int, bytes], None]] = {}
        self.globals: dict[str, tuple[int, int]] = {}
        self.keymap: tuple[int, bytes] | None = None
        if sock is None:
            sock = open_local_socket(path, timeout_s)
        self._sock = sock
        try:
            self._registry = self.new_id()
            self._handlers[self._registry] = self._on_registry
            self.send(1, 1, struct.pack("<I", self._registry))
            self.settle()
        except BaseException:
            self.close()
            raise

    def new_id(self) -> int:
        """Return the next object id."""
        self._next_id += 1
        return self._next_id

    def send(self, target: int, opcode: int, body: bytes = b"", fd: int | None = None) -> None:
        """Send one request, with a file descriptor when it carries one."""
        message = struct.pack("<II", target, (len(body) + 8) << 16 | opcode) + body
        self._sock.settimeout(self._timeout_s)
        if fd is None:
            self._sock.sendall(message)
        else:
            _send_with_file(self._sock, message, fd)

    def bind(self, interface: str, version: int) -> int:
        """Bind a global and return its object id."""
        found = self.globals.get(interface)
        if found is None:
            raise WaylandError(f"the compositor has no {interface}")
        name, offered = found
        new = self.new_id()
        self.send(
            self._registry,
            0,
            struct.pack("<I", name)
            + _text(interface)
            + struct.pack("<II", min(version, offered), new),
        )
        return new

    def read_keymap(self, seat: int) -> tuple[int, bytes]:
        """Return the format and text of the keymap that the seat uses now."""
        keyboard = self.new_id()
        self._handlers[keyboard] = self._on_keyboard
        self.send(seat, 1, struct.pack("<I", keyboard))
        self.settle()
        return self.keymap if self.keymap is not None else default_keymap()

    def listen(self, target: int, handler: Callable[[int, bytes], None] | None) -> None:
        """Hand the events of one object to ``handler``, or stop doing so with None."""
        if handler is None:
            self._handlers.pop(target, None)
        else:
            self._handlers[target] = handler

    def settle(self) -> None:
        """Return when the compositor has handled every request sent so far."""
        callback = self.new_id()
        done: list[int] = []
        self.listen(callback, lambda opcode, body: done.append(opcode))
        try:
            self.send(1, 0, struct.pack("<I", callback))
            self.wait_until(lambda: bool(done))
        finally:
            self.listen(callback, None)

    def wait_until(self, ready: Callable[[], bool]) -> None:
        """Handle events until ``ready`` says so, or raise when the deadline passes."""
        deadline = time.monotonic() + self._timeout_s
        while not ready():
            self._dispatch(deadline)

    def _dispatch(self, deadline: float) -> None:
        while len(self._buffer) < 8 or len(self._buffer) < self._size():
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("the Wayland compositor did not answer in time")
            self._sock.settimeout(left)
            data, fds = _receive(self._sock)
            self._fds.extend(fds)
            if not data:
                raise WaylandError("the Wayland compositor closed the connection")
            self._buffer += data
        size = self._size()
        if size < 8:
            raise WaylandError("the Wayland compositor sent a broken message")
        (target,) = struct.unpack_from("<I", self._buffer, 0)
        (opcode,) = struct.unpack_from("<H", self._buffer, 4)
        body = bytes(self._buffer[8:size])
        del self._buffer[:size]
        self._event(target, opcode, body)

    def _size(self) -> int:
        return int(struct.unpack_from("<H", self._buffer, 6)[0])

    def _event(self, target: int, opcode: int, body: bytes) -> None:
        if target == 1 and opcode == 0:
            _object, code, length = struct.unpack_from("<III", body, 0)
            reason = body[12 : 12 + length - 1].decode("utf-8", "replace")
            raise WaylandError(f"the Wayland compositor refused a request ({code}): {reason}")
        handler = self._handlers.get(target)
        if handler is not None:
            handler(opcode, body)

    def _on_registry(self, opcode: int, body: bytes) -> None:
        if opcode != 0:
            return
        name, length = struct.unpack_from("<II", body, 0)
        interface = body[8 : 8 + length - 1].decode("utf-8", "replace")
        (version,) = struct.unpack_from("<I", body, len(body) - 4)
        self.globals[interface] = (name, version)

    def _on_keyboard(self, opcode: int, body: bytes) -> None:
        if opcode != 0:
            return
        style, size = struct.unpack_from("<II", body, 0)
        if not self._fds:
            raise WaylandError("the Wayland compositor sent a keymap without its file")
        fd = self._fds.pop(0)
        try:
            self.keymap = (style, _read_file(fd, size))
        finally:
            os.close(fd)

    def close(self) -> None:
        """Close the connection and every file it was handed. Safe to call twice."""
        for fd in self._fds:
            try:
                os.close(fd)
            except OSError:
                pass
        self._fds = []
        try:
            if os.getpid() == self._owner:
                # A forked copy of this process has the same connection. End it for both.
                self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass

    def __del__(self) -> None:
        if getattr(self, "_sock", None) is not None:
            self.close()


class VirtualKeyboard:
    """A keyboard on the desktop's seat, for as long as this object is open."""

    def __init__(self, path: str, timeout_s: float = DEFAULT_WAYLAND_TIMEOUT_S) -> None:
        self._wire = WaylandConnection(path, timeout_s)
        try:
            seat = self._seat = self._wire.bind(SEAT, 1)
            style, keymap = self._wire.read_keymap(seat)
            keyboards = self._wire.bind(VIRTUAL_KEYBOARD, 1)
            self._keys = self._wire.new_id()
            self._wire.send(keyboards, 0, struct.pack("<II", seat, self._keys))
            fd = memory_file("taketurn-keymap")
            try:
                os.write(fd, keymap)
                self._wire.send(self._keys, 0, struct.pack("<II", style, len(keymap)), fd=fd)
            finally:
                os.close(fd)
            self._wire.settle()
        except BaseException:
            self._wire.close()
            raise

    @staticmethod
    def _now() -> int:
        return time.monotonic_ns() // 1_000_000 & 0xFFFFFFFF

    def key(self, code: int, down: bool) -> None:
        """Press or let go of one key, by its Linux input code."""
        self._wire.send(self._keys, 1, struct.pack("<III", self._now(), code, int(down)))

    def modifiers(self, held: int) -> None:
        """Set the modifiers that the keyboard says are held."""
        self._wire.send(self._keys, 2, struct.pack("<IIII", held, 0, 0, 0))

    def settle(self) -> None:
        """Return when the compositor has handled everything sent so far."""
        self._wire.settle()

    def close(self) -> None:
        """Remove the devices. The compositor lets go of whatever they still held."""
        self._wire.close()


class VirtualInput(VirtualKeyboard):
    """A keyboard and a pointer on the desktop's seat, for as long as this object is open."""

    def __init__(
        self,
        path: str,
        width: int,
        height: int,
        timeout_s: float = DEFAULT_WAYLAND_TIMEOUT_S,
    ) -> None:
        self._width = width
        self._height = height
        super().__init__(path, timeout_s)
        try:
            pointers = self._wire.bind(VIRTUAL_POINTER, 1)
            self._pointer = self._wire.new_id()
            self._wire.send(pointers, 0, struct.pack("<II", self._seat, self._pointer))
            self._wire.settle()
        except BaseException:
            self._wire.close()
            raise

    def start(self) -> None:
        """Do nothing. This desktop has let go of all that an ended session held."""

    def click(self, code: int) -> None:
        """Press a button and let go at once."""
        self.button(code, True)
        self.button(code, False)

    def move(self, x: int, y: int) -> None:
        """Move the pointer to a pixel of the desktop."""
        self._wire.send(
            self._pointer, 1, struct.pack("<IIIII", self._now(), x, y, self._width, self._height)
        )
        self._wire.send(self._pointer, 4)

    def button(self, code: int, down: bool) -> None:
        """Press or let go of one pointer button, by its Linux input code."""
        self._wire.send(self._pointer, 2, struct.pack("<III", self._now(), code, int(down)))
        self._wire.send(self._pointer, 4)

    def scroll(self, notches: int) -> None:
        """Turn the wheel. A positive number scrolls up."""
        step = -1 if notches > 0 else 1
        for _ in range(abs(notches)):
            self._wire.send(self._pointer, 5, struct.pack("<I", _AXIS_SOURCE_WHEEL))
            self._wire.send(
                self._pointer,
                7,
                struct.pack("<IIii", self._now(), _VERTICAL, step * _WHEEL_STEP, step),
            )
            self._wire.send(self._pointer, 4)


class ScreenReader:
    """Reads pixels of the desktop from its compositor, one connection per picture."""

    def __init__(self, path: str, timeout_s: float = DEFAULT_PICTURE_TIMEOUT_S) -> None:
        self._path = path
        self._timeout_s = timeout_s

    def read(self, x: int, y: int, width: int, height: int) -> tuple[int, int, bytes]:
        """Return the width, the height and the RGBA pixels of one part of the desktop.

        Raises:
            WaylandError: If the compositor refuses, or offers no pixel format that is known here.
            TimeoutError: If no picture arrives before the deadline.
        """
        wire = WaylandConnection(self._path, self._timeout_s)
        try:
            if SCREENCOPY in wire.globals:
                return self._read(wire, (x, y, width, height))
            return self._read_whole(wire, (x, y, width, height))
        finally:
            wire.close()

    def _read_whole(
        self, wire: WaylandConnection, region: tuple[int, int, int, int]
    ) -> tuple[int, int, bytes]:
        """Read the whole desktop with the newer protocol, and cut out the region."""
        shm = wire.bind("wl_shm", 1)
        output = wire.bind("wl_output", 1)
        sources = wire.bind(CAPTURE_SOURCE, 1)
        manager = wire.bind(CAPTURE, 1)
        source, session, frame = wire.new_id(), wire.new_id(), wire.new_id()
        sizes: list[tuple[int, int]] = []
        styles: list[int] = []
        known: list[bool] = []
        turned: list[int] = []
        ended: list[bool] = []

        def on_session(opcode: int, body: bytes) -> None:
            if opcode == 0:
                sizes.append(struct.unpack_from("<II", body, 0))
            elif opcode == 1:
                styles.append(struct.unpack_from("<I", body, 0)[0])
            elif opcode in (4, 5):
                known.append(opcode == 4)

        def on_frame(opcode: int, body: bytes) -> None:
            if opcode == 0:
                turned.append(struct.unpack_from("<I", body, 0)[0])
            elif opcode in (3, 4):
                ended.append(opcode == 3)

        wire.listen(session, on_session)
        wire.listen(frame, on_frame)
        wire.send(sources, 0, struct.pack("<II", source, output))
        wire.send(manager, 0, struct.pack("<III", session, source, 0))  # 0: without the pointer
        wire.send(session, 0, struct.pack("<I", frame))
        wire.wait_until(lambda: bool(known))
        usable = [one for one in styles if one in _SHM_BGR_FORMATS + _SHM_RGB_FORMATS]
        if not known[0] or not sizes or not usable:
            raise WaylandError("the Wayland compositor offers no picture in a known pixel format")
        (width, height), style = sizes[-1], usable[0]
        stride, size = width * 4, width * height * 4
        fd = memory_file("taketurn-frame")
        try:
            os.ftruncate(fd, size)
            pool, buffer = wire.new_id(), wire.new_id()
            wire.send(shm, 0, struct.pack("<Ii", pool, size), fd=fd)
            wire.send(pool, 0, struct.pack("<IiiiiI", buffer, 0, width, height, stride, style))
            wire.send(frame, 1, struct.pack("<I", buffer))
            wire.send(frame, 2, struct.pack("<iiii", 0, 0, width, height))
            wire.send(frame, 3)
            wire.wait_until(lambda: bool(ended))
            if not ended[0] or any(turned):
                raise WaylandError("the Wayland compositor could not copy the picture")
            raw = _read_file(fd, size)
        finally:
            os.close(fd)
        left, top = max(region[0], 0), max(region[1], 0)
        right, bottom = min(region[0] + region[2], width), min(region[1] + region[3], height)
        if len(raw) != size or right <= left or bottom <= top:
            raise WaylandError("the Wayland compositor sent a picture that is too small")
        rows = range(top, bottom)
        pixels = bytearray().join(
            raw[row * stride + left * 4 : row * stride + right * 4] for row in rows
        )
        if style in _SHM_BGR_FORMATS:
            pixels[0::4], pixels[2::4] = pixels[2::4], pixels[0::4]
        pixels[3::4] = b"\xff" * (len(pixels) // 4)
        return right - left, bottom - top, bytes(pixels)

    def _read(
        self, wire: WaylandConnection, region: tuple[int, int, int, int]
    ) -> tuple[int, int, bytes]:
        shm = wire.bind("wl_shm", 1)
        output = wire.bind("wl_output", 1)
        manager = wire.bind(SCREENCOPY, 1)
        frame = wire.new_id()
        offers: list[tuple[int, int, int, int]] = []
        flags: list[int] = []
        ended: list[bool] = []

        def on_frame(opcode: int, body: bytes) -> None:
            if opcode == 0:
                offers.append(struct.unpack_from("<IIII", body, 0))
            elif opcode == 1:
                flags.append(struct.unpack_from("<I", body, 0)[0])
            elif opcode in (2, 3):
                ended.append(opcode == 2)

        wire.listen(frame, on_frame)
        wire.send(manager, 1, struct.pack("<IiIiiii", frame, 0, output, *region))
        wire.wait_until(lambda: bool(offers or ended))
        known = [offer for offer in offers if offer[0] in _SHM_BGR_FORMATS + _SHM_RGB_FORMATS]
        if not known:
            raise WaylandError("the Wayland compositor offers no picture in a known pixel format")
        style, width, height, stride = known[0]
        size = stride * height
        fd = memory_file("taketurn-frame")
        try:
            os.ftruncate(fd, size)
            pool = wire.new_id()
            wire.send(shm, 0, struct.pack("<Ii", pool, size), fd=fd)
            buffer = wire.new_id()
            wire.send(pool, 0, struct.pack("<IiiiiI", buffer, 0, width, height, stride, style))
            wire.send(frame, 0, struct.pack("<I", buffer))
            wire.wait_until(lambda: bool(ended))
            if not ended[0]:
                raise WaylandError("the Wayland compositor could not copy the picture")
            raw = _read_file(fd, size)
        finally:
            os.close(fd)
        if len(raw) != size:
            raise WaylandError("the Wayland compositor sent a picture that is too short")
        rows = range(height - 1, -1, -1) if flags and flags[0] & _FRAME_Y_INVERT else range(height)
        if stride == width * 4 and not (flags and flags[0] & _FRAME_Y_INVERT):
            pixels = bytearray(raw)
        else:
            pixels = bytearray().join(raw[row * stride : row * stride + width * 4] for row in rows)
        if style in _SHM_BGR_FORMATS:
            pixels[0::4], pixels[2::4] = pixels[2::4], pixels[0::4]
        pixels[3::4] = b"\xff" * (width * height)
        return width, height, bytes(pixels)
