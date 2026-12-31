"""Tests of the parts for Selkies 2.3 and later: its list of windows, its pictures and its pointer.

The first half talks to a small HTTP server on this computer. The second half runs the adapter on a
model of a desktop without ``labwc``. What a real desktop does is proven by the live tests only.
"""

from __future__ import annotations

import base64
import json
import struct
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from taketurn.errors import (
    CapabilityUnavailableError,
    InputRejectedError,
    ObservationError,
)
from taketurn.window.adapters.base import KeyAction, PointerAction, ScreenPoint
from taketurn.window.adapters.selkies_api import (
    HELD_NOTE,
    DesktopInput,
    SelkiesWindows,
    computer_use_token,
    find_copy,
    match_windows,
    without_pointer,
)
from taketurn.window.adapters.selkies_cu import CuClient
from taketurn.window.adapters.selkies_ipc import (
    DesktopControlError,
    DesktopWindow,
    desktop_settings,
)
from taketurn.window.adapters.selkies_wayland import (
    SelkiesWaylandAdapter,
    capability_contract,
    desktop_has_labwc,
)
from taketurn.window.adapters.selkies_wl import BUTTON_CODES, VirtualKeyboard
from taketurn.window.adapters.selkies_x11 import XConnection, XWindow
from taketurn.window.models import WindowSelector
from tests.helpers.selkies_model import ModelDesktop

MINE, OTHER = 100, 200
CODES = dict(BUTTON_CODES)


# --- the list of windows ------------------------------------------------------------------------


class Desktop:
    """Answers like the window list of Selkies."""

    def __init__(self) -> None:
        self.status, self.body = 200, b""
        self.asked: list[tuple[str, str | None]] = []
        desktop = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                desktop.asked.append((self.path, self.headers.get("Authorization")))
                self.send_response(desktop.status)
                self.end_headers()
                self.wfile.write(desktop.body)

            def log_message(self, *_args: object) -> None: ...

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = str(self.server.server_address[1])

    def client(self, **settings: str) -> SelkiesWindows:
        return SelkiesWindows({"CUSTOM_PORT": self.port, **settings})


@pytest.fixture
def http_desktop() -> Iterator[Desktop]:
    desktop = Desktop()
    thread = threading.Thread(target=desktop.server.serve_forever, args=(0.01,))
    thread.start()
    yield desktop
    desktop.server.shutdown()
    thread.join()
    desktop.server.server_close()


def entry(number: int, **facts: object) -> dict[str, object]:
    return {
        **{"id": number, "protocol": "x11", "pid": 4321, "title": f"w{number}", "mapped": True},
        **{"minimized": False, "other_desktop": False, "shaded": False, "focused": False},
        **{"rect": [10, 20, 300, 200], "frame": [8, 0, 304, 222], **facts},
    }


def test_the_list_is_read_with_the_topmost_first(http_desktop: Desktop) -> None:
    windows = [
        entry(1),
        entry(2, mapped=False),
        entry(3, protocol="wayland", pid=77, title=None),
        entry(4, focused=True, minimized=True),
    ]
    http_desktop.body = json.dumps(
        {"windows": windows, "surfaces": [{"rect": [0, 0, 1920, 30]}]}
    ).encode()
    found = http_desktop.client(PASSWORD="secret").windows()
    assert [(one.title, one.pid, one.order) for one in found] == [
        ("", 0, None),  # the panel that Selkies draws itself
        ("w4", 0, 4),  # what an X11 program says about its process proves nothing
        ("", 77, None),
        ("w1", 0, 1),
    ]
    assert found[1].minimized and found[1].focused
    assert found[3].frame == (8, 0, 304, 222) and found[3].overlaps(9, 1, 1, 1)
    pair = base64.b64encode(b"abc:secret").decode()
    assert http_desktop.asked == [("/api/pelorus/desktop", f"Basic {pair}")]


def test_a_master_token_opens_the_list_too(http_desktop: Desktop) -> None:
    http_desktop.body = b'{"windows": [], "surfaces": []}'
    assert http_desktop.client(SELKIES_MASTER_TOKEN="master").focused() is None
    assert http_desktop.asked[0][1] == "Bearer master"


@pytest.mark.parametrize(
    ("status", "body", "said"),
    [
        (404, b"", "SELKIES_PELORUS=true"),
        (401, b"", "PASSWORD"),
        (403, b"", "PASSWORD"),
        (500, b"", "error 500"),
        (200, b"no json", "no JSON"),
        (200, b"[]", "no list"),
        (200, b'{"windows": [{"mapped": true}], "surfaces": []}', "no known way"),
    ],
)
def test_a_list_that_cannot_be_read_says_why_and_no_secret(
    http_desktop: Desktop, status: int, body: bytes, said: str
) -> None:
    http_desktop.status, http_desktop.body = status, body
    with pytest.raises(DesktopControlError, match=said) as caught:
        http_desktop.client(PASSWORD="secret").windows()
    assert "secret" not in str(caught.value)
    assert base64.b64encode(b"abc:secret").decode() not in str(caught.value)


def test_a_desktop_without_a_token_takes_no_pointer() -> None:
    assert computer_use_token({"SELKIES_COMPUTER_USE_TOKEN": "abc123"}) == "abc123"
    for bad in ({}, {"SELKIES_COMPUTER_USE_TOKEN": "a b"}):
        with pytest.raises(DesktopControlError, match="SELKIES_COMPUTER_USE_TOKEN"):
            computer_use_token(bad)


def test_what_selkies_wrote_down_counts_more_than_the_environment(tmp_path: Path) -> None:
    env = {"XDG_RUNTIME_DIR": str(tmp_path), "PASSWORD": "old", "CUSTOM_USER": "me"}
    assert desktop_settings(env)["PASSWORD"] == "old"
    (tmp_path / "selkies-session-env.json").write_text('{"PASSWORD": "new", "OTHER": 3}')
    found = desktop_settings(env)
    assert (found["PASSWORD"], found["CUSTOM_USER"], "OTHER" in found) == ("new", "me", False)


def test_the_kind_of_desktop_is_told_by_its_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "taketurn.window.adapters.selkies_desktop.DEFAULT_RUNTIME_DIR", str(tmp_path / "none")
    )
    env = {"XDG_RUNTIME_DIR": str(tmp_path)}
    (tmp_path / "selkies-display-wayland-0").touch()
    assert desktop_has_labwc(env) is False
    (tmp_path / "labwc.sock").touch()
    assert desktop_has_labwc(env) is True


# --- which X window an entry stands for ---------------------------------------------------------


class Windows:
    def __init__(self, *windows: XWindow) -> None:
        self._windows = {one.xid: one for one in windows}

    def client_order(self) -> list[int]:
        return list(self._windows)

    def describe(self, window: int) -> XWindow | None:
        return self._windows.get(window)


def x_window(xid: int, title: str, pid: int, x: int = 0) -> XWindow:
    return XWindow(xid, title, "app", pid, x, 0, 100, 100, True, False)


def listed(title: str, order: int, x: int = 0) -> DesktopWindow:
    return DesktopWindow(0, x, 0, 100, 100, title, False, False, xid=0, order=order)


def test_title_and_place_say_which_window_it_is_and_the_order_only_between_twins() -> None:
    server = Windows(
        x_window(1, "twin", 11),
        x_window(2, "café", 22),
        x_window(3, "twin", 33),
        x_window(4, "b", 44),
    )
    entries = [listed("twin", 9), listed("b", 1), listed("caf\ufffd", 5), listed("twin", 2)]
    assert [(one.xid, one.pid) for one in match_windows(entries, server)] == [
        (3, 33),
        (4, 44),
        (2, 22),
        (1, 11),
    ]


def test_an_entry_that_fits_no_window_stays_foreign() -> None:
    server = Windows(x_window(1, "a", 11), x_window(2, "twin", 22))
    entries = [listed("a", 1, x=5), listed("twin", 2), listed("twin", 3)]
    assert match_windows(entries, server) == entries


# --- pictures -----------------------------------------------------------------------------------


RED, RED_OWN = b"\xff\x00\x00\xff", b"\x00\x00\xff\x00"  # on the screen, and at the X server
WHITE = b"\xff" * 4


def test_a_picture_counts_only_when_it_equals_a_copy() -> None:
    assert find_copy(RED * 4, [(WHITE * 4, False), (RED_OWN * 4, False)], 2) == RED_OWN * 4
    assert find_copy(RED * 3 + WHITE, [(RED_OWN * 4, False)], 2) is None
    assert find_copy(RED * 4, [(RED_OWN * 3, False)], 2) is None
    assert find_copy(RED * 4, [], 2) is None


def test_skipped_parts_are_not_compared_but_something_can_have_to_be_left() -> None:
    shot, own = RED * 3 + WHITE, [(RED_OWN * 4, False)]
    assert find_copy(shot, own, 2, [(1, 1, 2, 2)]) is not None
    assert find_copy(shot, own, 2, [(1, 1, 2, 2)], needs_rest=True) is not None
    assert find_copy(shot, own, 2, [(0, 0, 2, 2)], needs_rest=True) is None


def test_where_a_window_lets_something_through_only_its_solid_pixels_count() -> None:
    solid, clear = b"\x00\x00\xff\xff", b"\x00\x00\x00\x80"
    assert find_copy(RED + WHITE, [(solid + clear, True)], 2) is not None
    assert find_copy(WHITE + WHITE, [(solid + clear, True)], 2) is None
    assert find_copy(WHITE + WHITE, [(clear + clear, True)], 2) is None


def test_the_pointer_is_replaced_by_the_windows_own_pixels() -> None:
    assert without_pointer(RED * 3 + WHITE, RED_OWN * 4, 2, (1, 1, 2, 2)) == RED * 4


# --- the pointer --------------------------------------------------------------------------------


class ComputerUse:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.note: Path | None = None
        self.fails = False

    def __call__(self, _url: str, payload: dict[str, Any], _timeout: float) -> dict[str, Any]:
        action = str(payload.get("action", "status"))
        noted = self.note is not None and self.note.exists()
        self.asked.append(f"{action}{' noted' if noted else ''}")
        return {"error": "no answer"} if self.fails else {"result": "ok"}


@pytest.fixture
def pointer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[DesktopInput, ComputerUse]:
    monkeypatch.setattr(VirtualKeyboard, "__init__", lambda _self, _path: None)
    monkeypatch.setattr(VirtualKeyboard, "close", lambda _self: None)
    api = ComputerUse()
    api.note = tmp_path / HELD_NOTE
    devices = DesktopInput("nowhere", CuClient(transport=api), api.note)
    api.asked.clear()
    return devices, api


def test_a_button_is_noted_down_before_it_is_pressed(
    pointer: tuple[DesktopInput, ComputerUse],
) -> None:
    devices, api = pointer
    devices.start()
    assert api.asked == [], "nothing is let go of without a note"
    devices.button(CODES["left"], True)
    devices.button(CODES["left"], False)
    assert api.asked == ["left_mouse_down noted", "left_mouse_up noted"]
    assert api.note is not None and not api.note.exists()


def test_the_next_session_lets_go_of_what_a_dead_one_held(
    pointer: tuple[DesktopInput, ComputerUse],
) -> None:
    devices, api = pointer
    assert api.note is not None
    api.note.touch()
    devices.start()
    assert api.asked == ["left_mouse_up noted"] and not api.note.exists()


def test_a_release_that_failed_leaves_the_note_for_the_next_one(
    pointer: tuple[DesktopInput, ComputerUse],
) -> None:
    devices, api = pointer
    devices.button(CODES["left"], True)
    api.fails = True
    devices.close()
    assert api.note is not None and api.note.exists()


def test_only_the_left_button_can_go_down_alone(pointer: tuple[DesktopInput, ComputerUse]) -> None:
    devices, api = pointer
    with pytest.raises(OSError, match="only click"):
        devices.button(CODES["right"], True)
    assert api.asked == []
    devices.click(CODES["right"])
    devices.scroll(-2)
    assert api.asked == ["right_click", "scroll"]


# --- the adapter on a desktop without labwc -----------------------------------------------------


@pytest.fixture
def desktop() -> ModelDesktop:
    model = ModelDesktop(width=160, height=90, has_labwc=False)
    model.add(MINE, "mine")
    model.add(OTHER, "other")
    return model


@pytest.fixture
def adapter(desktop: ModelDesktop, tmp_path: Path) -> SelkiesWaylandAdapter:
    return desktop.adapter(tmp_path / "seat")


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait two seconds for what the model will never do."""
    monkeypatch.setattr("taketurn.window.adapters.selkies_desktop._FOCUS_TIMEOUT_S", 0.1)


def handle_of(adapter: SelkiesWaylandAdapter, pid: int = MINE) -> str:
    return adapter.enumerate_windows(WindowSelector(process_id=pid))[0].handle


def buttons_of(desktop: ModelDesktop, pid: int) -> int:
    return sum(who == pid and kind == "button" for who, kind, _what in desktop.received)


def test_a_raised_window_gets_its_click_although_the_server_has_another_order(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    for turn, pid in enumerate((MINE, OTHER, MINE), 1):
        adapter.send_pointer(handle_of(adapter, pid), ScreenPoint(5, 5), PointerAction.CLICK)
        assert buttons_of(desktop, MINE) + buttons_of(desktop, OTHER) == turn
    assert (buttons_of(desktop, MINE), buttons_of(desktop, OTHER)) == (2, 1)


def test_a_window_that_stays_on_top_is_found_by_looking(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    desktop.pinned.add(desktop.windows[1].xid)  # and the list says that ours is on top
    with pytest.raises(InputRejectedError, match=f"process {OTHER}"):
        adapter.send_pointer(handle_of(adapter), ScreenPoint(5, 5), PointerAction.CLICK)
    with pytest.raises(ObservationError):
        adapter.capture_client_area(handle_of(adapter))
    assert desktop.received == []
    assert not [line for line in desktop.log if line.startswith("put_below")]


def test_a_picture_waits_until_the_screen_has_caught_up(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    desktop.late_pictures = 3
    assert adapter.capture_client_area(handle_of(adapter)).pixels[0] == MINE
    assert desktop.late_pictures == 0


def test_a_screen_that_never_shows_the_window_gives_no_picture(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    desktop.late_pictures = 100000
    with pytest.raises(ObservationError, match="did not show"):
        adapter.capture_client_area(handle_of(adapter))


@pytest.mark.parametrize("known", [True, False])
def test_the_painted_pointer_is_no_part_of_the_picture(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, known: bool
) -> None:
    desktop.place, desktop.cursor, desktop.cursor_known = (20, 20), (20, 20, 30, 34), known
    seen = adapter.capture_client_area(handle_of(adapter)).pixels
    assert seen == bytes((MINE, 0, 0, 255)) * (160 * 90)


@pytest.mark.parametrize(
    ("focus", "note"),
    [("menu", "nothing"), ("menu", "menu"), ("menu", "window"), ("window", "menu")],
)
def test_an_open_menu_of_the_program_keeps_the_focus(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, focus: str, note: str
) -> None:
    handle = handle_of(adapter, OTHER)
    menu = desktop.add(OTHER, "menu", x=50, y=40, width=30, height=30, override_redirect=True)
    known = {"nothing": 0, "menu": menu.xid, "window": desktop.windows[1].xid}
    desktop.menu_focus, desktop.menu_note = known[focus], known[note]
    adapter.capture_client_area(handle)
    adapter.send_pointer(handle, ScreenPoint(60, 50), PointerAction.CLICK)
    assert desktop.menu_focus == known[focus] and desktop.log == [], "to activate would close it"


def test_the_menu_of_another_program_does_not_count(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    menu = desktop.add(MINE, "menu", x=50, y=40, width=30, height=30, override_redirect=True)
    desktop.menu_focus = menu.xid
    adapter.send_key(handle_of(adapter, OTHER), "a", KeyAction.PRESS)
    assert any(line.startswith("activate") for line in desktop.log)


def test_a_button_that_cannot_be_held_is_refused_and_can_still_click(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    with pytest.raises(CapabilityUnavailableError) as caught:
        adapter.send_pointer(handle, ScreenPoint(5, 5), PointerAction.DOWN, "right")
    assert caught.value.recovery_hint and desktop.received == []
    adapter.send_pointer(handle, ScreenPoint(5, 5), PointerAction.CLICK, "right")
    receipt = adapter.take_receipt()
    assert receipt is not None and receipt.evidence == "event_record"
    assert buttons_of(desktop, MINE) == 1 and desktop.buttons == 0


def test_the_contract_says_what_this_desktop_cannot_do(adapter: SelkiesWaylandAdapter) -> None:
    contract: Any = adapter.capability_contract()
    assert contract == capability_contract(has_labwc=False)
    assert contract["desktop"] == "selkies_window_manager" and contract["fallback"] == "none"
    refused = {one["capability"] for one in contract["unsupported"]}
    assert {"hold_right_button", "hold_middle_button"} <= refused
    older: Any = capability_contract()
    assert not refused & {"hold_left_button"}
    assert "hold_right_button" not in {one["capability"] for one in older["unsupported"]}


def test_a_window_that_the_desktop_names_twice_is_one_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    link = XConnection.__new__(XConnection)
    link.root = 1
    named = struct.pack("<IIIII", 7, 9, 9, 8, 7)
    monkeypatch.setattr(link, "_property", lambda window, name: named, raising=False)
    assert link.client_list() == [7, 9, 8]
    assert link.client_order() == [7, 9, 8]
