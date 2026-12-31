"""TakeTurn's own window, as the library wants to see a window. For a system on which the library knows none: macOS.

There the window does by itself what the library does elsewhere: it takes the picture of its page, and it gives a key to its page. So the
player allows no program to look at the screen or to press keys, and a key can go into no other window. The rules are the same. A key goes
down only while the game is in front, and it always comes up.
"""

import base64
import time

from taketurn.errors import InputRejectedError, ObservationError, WindowNotFoundError
from taketurn.window.adapters.base import AdapterCapabilityProfile, BoundsPair, KeyAction, WindowAdapterError
from taketurn.window.models import Bounds, CapturedImage, CoordinateSpace, MonitorInfo

from taketurn_host.pipe import Gone, Refused

GONE = Gone, Refused, TimeoutError
# The names that the library takes: the key and the code of a page, and the number that Windows has for it
NAMED = {
    "enter": ("Enter", "Enter", 13, "\r"), "return": ("Enter", "Enter", 13, "\r"), "tab": ("Tab", "Tab", 9, ""),
    "escape": ("Escape", "Escape", 27, ""), "esc": ("Escape", "Escape", 27, ""), "space": (" ", "Space", 32, " "),
    "backspace": ("Backspace", "Backspace", 8, ""), "delete": ("Delete", "Delete", 46, ""), "shift": ("Shift", "ShiftLeft", 16, ""),
    "ctrl": ("Control", "ControlLeft", 17, ""), "control": ("Control", "ControlLeft", 17, ""), "alt": ("Alt", "AltLeft", 18, ""),
    "left": ("ArrowLeft", "ArrowLeft", 37, ""), "up": ("ArrowUp", "ArrowUp", 38, ""), "right": ("ArrowRight", "ArrowRight", 39, ""),
    "down": ("ArrowDown", "ArrowDown", 40, ""),
}
SIGNS = {";": ("Semicolon", 186), "=": ("Equal", 187), ",": ("Comma", 188), "-": ("Minus", 189), ".": ("Period", 190), "/": ("Slash", 191),
         "`": ("Backquote", 192), "[": ("BracketLeft", 219), "\\": ("Backslash", 220), "]": ("BracketRight", 221), "'": ("Quote", 222)}


def key_of(name: str) -> tuple[str, str, int, str]:
    """A key by the library's name: what a page gets as key and code, its number, and the letter that it types."""
    if found := NAMED.get(name.lower()):
        return found
    if name == " ":
        return NAMED["space"]
    if len(name) == 1 and name.isascii() and name.isalnum():
        return name, f"{'Digit' if name.isdigit() else 'Key'}{name.upper()}", ord(name.upper()), name
    if name in SIGNS:
        return name, *SIGNS[name], name
    raise InputRejectedError(key_repr=name, reason="no such key")


class Own:
    """surface: gives our own window by its handle, or nothing."""

    def __init__(self, surface):
        self.surface = surface

    def capability_profile(self) -> AdapterCapabilityProfile:
        return AdapterCapabilityProfile(platform="macos", backend="taketurn-window", records={})

    def _its(self, handle: str):
        if its := self.surface(handle):
            return its
        raise WindowNotFoundError(handle=handle)

    def _now(self, handle: str) -> dict:
        try:
            return self._its(handle).helper.ask("surface")
        except GONE:
            raise WindowNotFoundError(handle=handle) from None

    # Looking

    def enumerate_windows(self, selector=None) -> list:
        its = self.surface(selector.handle) if selector and selector.handle else None
        return its.listed() if its else []

    def get_bounds(self, handle: str) -> BoundsPair:
        wide, high = self._now(handle)["inside"]
        return BoundsPair(client=Bounds(0, 0, wide, high, CoordinateSpace.CLIENT), window=Bounds(0, 0, wide, high, CoordinateSpace.SCREEN))

    def is_alive(self, handle: str) -> bool:
        its = self.surface(handle)
        return bool(its and its.poll() is None)

    def is_renderable(self, handle: str) -> bool:
        its = self.surface(handle)
        return bool(its and any(one.is_visible for one in its.listed()))

    def dpi_scale(self, handle: str) -> float:
        self._its(handle)
        return 1.0  # all our sizes are in real pixels

    def monitor_of(self, handle: str) -> MonitorInfo:
        return MonitorInfo("screen", self.get_bounds(handle).window)

    def capture_client_area(self, handle: str, region=None) -> CapturedImage:
        its, began = self._its(handle), time.monotonic()
        page = its.sight()
        try:
            seen = its.helper.ask("picture")
        except GONE as error:
            raise ObservationError("taketurn-window", f"no picture: {error or type(error).__name__}") from None
        if its.sight() != page:
            raise ObservationError("taketurn-window", "the page changed")
        wide, high, pixels = seen["wide"], seen["high"], base64.b64decode(seen["pixels"])
        if region:
            rows = (pixels[(at * wide + region.x) * 4:][:region.width * 4] for at in range(region.y, region.y + region.height))
            wide, high, pixels = region.width, region.height, b"".join(rows)
        return CapturedImage(wide, high, wide * 4, "BGRA32", pixels, "taketurn-window", round(time.time() * 1000), (time.monotonic() - began) * 1000)

    # Playing

    def focus_once(self, handle: str) -> bool:
        its = self.surface(handle)
        return bool(its and its.front and its.typing())

    def bring(self, handle: str) -> bool:
        its = self.surface(handle)
        if its and not its.front:
            try:
                its.helper.ask("raise")
            except GONE:
                return False
        return self.focus_once(handle)

    def send_key(self, handle: str, key: str = "", action=None, **more) -> None:
        its, (name, code, number, text) = self.surface(handle), key_of(key)
        for up in {KeyAction.DOWN: (False,), KeyAction.UP: (True,)}.get(action, (False, True)):
            if not up and not self.focus_once(handle):
                raise InputRejectedError(key_repr=key, reason="the game is not in front")
            try:
                said = its.helper.ask("gamekey", key=name, code=code, number=number, text=text, up=up)["said"] if its else "gone"
            except GONE:
                said = "gone"
            if said != "ok" and not up:
                raise InputRejectedError(key_repr=key, reason="the game is not in front")

    def send_pointer(self, handle: str, point, action, button=None, scroll_delta: int = 0) -> None:
        raise InputRejectedError(key_repr=button or "pointer", reason="TakeTurn clicks nowhere in this window")

    def desired_error_type(self) -> type[Exception]:
        return WindowAdapterError

    def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
        return type(f"OwnWindowError_{origin_type.__name__}", (WindowAdapterError, origin_type), {})
