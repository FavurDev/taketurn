"""Tests of the Selkies Wayland adapter on a model of a desktop, and of its Computer Use client.

Nothing here proves that a real desktop behaves like the model. The live tests in
``tests/linux/test_selkies_live.py`` do that.
"""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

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
    KeyAction,
    PointerAction,
    ScreenPoint,
    SharedSeatAdapter,
    WindowPlatformAdapter,
)
from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter
from taketurn.window.models import Bounds, CoordinateSpace, WindowSelector
from tests.helpers.selkies_model import FIRST_KEYCODE, ModelDesktop, moved

MINE, OTHER = 100, 200


@pytest.fixture
def desktop() -> ModelDesktop:
    model = ModelDesktop()
    model.add(MINE, "mine")
    model.add(OTHER, "other")
    return model


@pytest.fixture
def adapter(desktop: ModelDesktop, tmp_path: Path) -> SelkiesWaylandAdapter:
    return desktop.adapter(tmp_path / "seat")


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait two seconds for what the model will never do."""
    for name in ("_FOCUS_TIMEOUT_S", "_CONFIRM_TIMEOUT_S"):
        monkeypatch.setattr(f"taketurn.window.adapters.selkies_desktop.{name}", 0.05)
    # As long as the wait itself, the grace would lose the race whenever the machine pauses.
    monkeypatch.setattr("taketurn.window.adapters.selkies_desktop._RECORD_GRACE_S", 0.0)


def handle_of(adapter: SelkiesWaylandAdapter, pid: int = MINE) -> str:
    return adapter.enumerate_windows(WindowSelector(process_id=pid))[0].handle


def at(x: int = 10, y: int = 10) -> ScreenPoint:
    return ScreenPoint(x, y)


# --- the Computer Use client ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "non_loopback_url",
    [
        "http://192.0.2.1:5000/",
        "http://example.com:5000/",
        "http://10.0.0.5:5000/",
        "https://192.0.2.10:5000/",
    ],
)
def test_cu_client_rejects_non_loopback_endpoint_without_sending_request(
    non_loopback_url: str,
) -> None:
    """Constructing CuClient with a non-loopback URL raises TakeTurnError and sends no request."""
    # Arrange
    from taketurn.window.adapters.selkies_cu import CuClient

    transport_calls: list[Any] = []

    def fake_transport(*args: Any, **kwargs: Any) -> Any:
        transport_calls.append((args, kwargs))
        return {"result": "ok"}

    # Act & Assert
    with pytest.raises(TakeTurnError):
        CuClient(base_url=non_loopback_url, transport=fake_transport)

    assert transport_calls == [], f"Expected zero transport calls, got {transport_calls!r}"


@pytest.mark.parametrize(
    "loopback_url",
    [
        "http://127.0.0.1:5000/",
        "http://localhost:5000/",
        "http://[::1]:5000/",
    ],
)
def test_cu_client_accepts_loopback_endpoints(loopback_url: str) -> None:
    """Constructing CuClient with loopback endpoints succeeds without sending a request."""
    # Arrange
    from taketurn.window.adapters.selkies_cu import CuClient

    transport_calls: list[Any] = []

    def fake_transport(*args: Any, **kwargs: Any) -> Any:
        transport_calls.append((args, kwargs))
        return {"result": "ok"}

    # Act
    client = CuClient(base_url=loopback_url, transport=fake_transport)

    # Assert
    assert client is not None
    assert transport_calls == []


def test_cu_client_maps_connection_refused_to_typed_taketurn_error_with_origin() -> None:
    """A transport raising ConnectionRefusedError maps to a typed TakeTurnError carrying origin."""
    # Arrange
    from taketurn.window.adapters.selkies_cu import CuClient

    origin_error = ConnectionRefusedError(111, "Connection refused")

    def refusing_transport(*args: Any, **kwargs: Any) -> Any:
        raise origin_error

    client = CuClient(base_url="http://127.0.0.1:5000/", transport=refusing_transport)

    # Act
    with pytest.raises(TakeTurnError) as exc_info:
        client.screenshot()

    # Assert
    err = exc_info.value
    carries_origin = (
        err.__cause__ is origin_error
        or getattr(err, "origin", None) is origin_error
        or "Connection refused" in str(err)
    )
    assert carries_origin, f"Expected typed TakeTurnError carrying origin, got {err!r}"


@pytest.mark.parametrize("feature", ["recording_tap", "audio", "accessibility_tree"])
def test_unsupported_selkies_capabilities_raise_typed_capability_error(
    tmp_path: Path,
    feature: str,
) -> None:
    """Requesting recording tap, audio, or accessibility tree raises CapabilityUnavailableError."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *args, **kwargs: {"result": "ok"},
    )

    # Act & Assert
    with pytest.raises(CapabilityUnavailableError) as exc_info:
        adapter.require_capability(feature)

    assert exc_info.value.code == "TT-090"
    message = str(exc_info.value)
    assert feature in message, f"Expected capability {feature!r} in error message: {message!r}"
    assert (
        "selkies-wayland" in message
    ), f"Expected backend 'selkies-wayland' in error message: {message!r}"


def test_cu_client_error_paths_raise_observation_error_not_type_error() -> None:
    """RF-79832badd5eeb3da3c53: CU error, bad cursor_position, and missing data raise ObservationError."""
    from taketurn.errors import ObservationError
    from taketurn.window.adapters.selkies_cu import CuClient

    client_err = CuClient(transport=lambda *a, **kw: {"error": "boom"})
    with pytest.raises(ObservationError) as exc_err:
        client_err.post("screenshot")
    assert exc_err.value.backend == "selkies-wayland"
    assert "boom" in exc_err.value.reason

    client_cursor = CuClient(transport=lambda *a, **kw: {"text": "unparseable"})
    with pytest.raises(ObservationError) as exc_cur:
        client_cursor.cursor_position()
    assert exc_cur.value.backend == "selkies-wayland"

    client_missing = CuClient(transport=lambda *a, **kw: {"result": "ok"})
    with pytest.raises(ObservationError) as exc_img:
        client_missing.screenshot()
    assert exc_img.value.backend == "selkies-wayland"


def test_cu_client_non_dict_json_body_maps_to_window_adapter_error() -> None:
    """RF-1d2cb6d0bffc6fb331c0: non-dict JSON body from transport maps to WindowAdapterError."""
    from taketurn.window.adapters.base import WindowAdapterError
    from taketurn.window.adapters.selkies_cu import CuClient

    client = CuClient(transport=lambda *a, **kw: ["not", "a", "dict"])  # type: ignore[arg-type,return-value]
    with pytest.raises(WindowAdapterError):
        client.post("screenshot")

    def raising_type_error(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise TypeError("unexpected non-dict JSON")

    client_te = CuClient(transport=raising_type_error)
    with pytest.raises(WindowAdapterError):
        client_te.post("screenshot")


def test_spawn_error_type_returns_derived_class_compatible_with_wrap_adapter_error(
    tmp_path: Path,
) -> None:
    """RF-bcda02a3661987549002: spawn_error_type returns a type usable by fresh_error_type/wrap_adapter_error."""
    from taketurn.window.adapters.base import WindowAdapterError
    from taketurn.window.adapters.base import fresh_error_type, wrap_adapter_error
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
    )
    derived = fresh_error_type(adapter, OSError("disk full"))
    assert isinstance(derived, type)
    assert issubclass(derived, WindowAdapterError)
    assert issubclass(derived, OSError)

    wrapped = wrap_adapter_error(adapter, OSError("disk full"))
    assert isinstance(wrapped, WindowAdapterError)
    assert isinstance(wrapped, OSError)


# --- the window stays bound to its process --------------------------------------------------------


def test_the_adapter_has_both_seams(adapter: SelkiesWaylandAdapter) -> None:
    assert isinstance(adapter, WindowPlatformAdapter)
    assert isinstance(adapter, SharedSeatAdapter)


def test_a_handle_names_window_process_and_start_time(adapter: SelkiesWaylandAdapter) -> None:
    assert handle_of(adapter) == "0x20000f-100-1100"
    assert adapter.verify_owner("0x20000f", MINE) == "0x20000f-100-1100"
    with pytest.raises(WindowOwnershipError):
        adapter.verify_owner("0x20000f", OTHER)


def test_a_window_without_a_known_owner_is_not_offered(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    desktop.add(None, "nameless")
    assert {one.process_id for one in adapter.enumerate_windows()} == {MINE, OTHER}


@pytest.mark.parametrize("change", ["process", "start"])
def test_a_substituted_window_is_refused_everywhere(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, change: str
) -> None:
    handle = handle_of(adapter)
    if change == "process":
        desktop.windows[0] = moved(desktop.windows[0], pid=OTHER)
    else:
        desktop.starts[MINE] += 1  # the number was used again by a later process
    for attempt in (
        lambda: adapter.send_key(handle, "a", KeyAction.PRESS),
        lambda: adapter.send_pointer(handle, at(), PointerAction.CLICK),
        lambda: adapter.capture_client_area(handle),
        lambda: adapter.get_bounds(handle),
    ):
        with pytest.raises(WindowOwnershipError):
            attempt()
    assert adapter.is_alive(handle) is False
    assert desktop.received == []


def test_a_closed_window_is_refused(desktop: ModelDesktop, adapter: SelkiesWaylandAdapter) -> None:
    handle = handle_of(adapter)
    desktop.remove(MINE)
    with pytest.raises(WindowNotFoundError):
        adapter.send_key(handle, "a", KeyAction.PRESS)
    with pytest.raises(WindowNotFoundError):
        adapter.capture_client_area(handle)
    assert desktop.received == []


# --- delivery -------------------------------------------------------------------------------------


def test_input_reaches_the_bound_window_and_leaves_a_receipt(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    adapter.send_key(handle, "A", KeyAction.PRESS)
    receipt = adapter.take_receipt()
    assert receipt is not None
    assert receipt.to_dict() == {
        "status": "delivered",
        "evidence": "event_record",
        "window": handle,
        "recipient_pid": MINE,
        "steps": 4,
        "released_to": None,
    }
    assert adapter.take_receipt() is None
    adapter.send_pointer(handle, at(5, 6), PointerAction.CLICK, "right")
    assert desktop.keys_of(MINE) == "A"
    assert (MINE, "button", (5, 6)) in desktop.received
    assert all(who == MINE for who, _kind, _what in desktop.received)
    assert desktop.down == set() and desktop.buttons == 0


def test_a_window_that_does_not_get_the_focus_gets_nothing(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    desktop.focus_works = False
    with pytest.raises(WindowFocusError):
        adapter.send_key(handle_of(adapter), "a", KeyAction.PRESS)
    assert adapter.focus_once(handle_of(adapter)) is False
    assert desktop.received == []


@pytest.mark.parametrize("moment", ["key_down", "button_down"])
def test_focus_lost_at_the_last_moment_is_reported_as_misdelivered(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, moment: str
) -> None:
    handle, thief = handle_of(adapter), desktop.windows[1].xid

    def steal(what: str) -> None:
        if what == moment:
            desktop.raise_window(thief)

    desktop.before = steal
    with pytest.raises(InputDeliveryUncertainError) as caught:
        if moment == "key_down":
            adapter.send_key(handle, "a", KeyAction.PRESS)
        else:
            adapter.send_pointer(handle, at(), PointerAction.CLICK)
    assert caught.value.status == "misdelivered"
    assert str(OTHER) in caught.value.reason
    assert desktop.down == set() and desktop.buttons == 0, "nothing stays pressed"
    desktop.before = lambda _what: None
    desktop.received.clear()
    adapter.send_key(handle, "b", KeyAction.PRESS)  # and the session goes on
    assert desktop.keys_of(MINE) == "b"


def test_input_that_nobody_was_seen_to_receive_is_uncertain(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    desktop.records = False
    handle = handle_of(adapter)
    adapter.send_key(handle, "a", KeyAction.PRESS)  # the server still shows that it was held here
    receipt = adapter.take_receipt()
    assert receipt is not None and receipt.evidence == "server_state"

    desktop.before = lambda what: desktop.remove(MINE) if what == "key_down" else None
    with pytest.raises(InputDeliveryUncertainError) as caught:
        adapter.send_key(handle, "a", KeyAction.PRESS)
    assert caught.value.status == "uncertain"


def test_a_text_that_breaks_off_says_how_much_arrived(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    handle, presses = handle_of(adapter), []

    def close_after_two(what: str) -> None:
        if what == "key_down":
            presses.append(what)
        if what == "key_up" and len(presses) == 2:
            desktop.focus_works = False
            desktop.raise_window(desktop.windows[0].xid)

    desktop.before = close_after_two
    with pytest.raises(InputDeliveryUncertainError) as caught:
        with adapter.input_batch(handle, "type_text", list("abcd")):
            for char in "abcd":
                adapter.send_key(handle, char, KeyAction.PRESS)
    assert caught.value.operation == "type_text"
    assert caught.value.status == "partial"
    assert caught.value.confirmed_steps == 4
    assert desktop.keys_of(MINE) == "ab"
    assert desktop.keys_of(OTHER) == ""


def test_a_text_with_an_unknown_character_is_refused_whole(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    with pytest.raises(InputRejectedError):
        with adapter.input_batch(handle, "type_text", ["a", "\u6f22"]):
            raise AssertionError("no step may start")
    for wrong in ("", "ctrl+a", "nosuchkey"):
        with pytest.raises(InputRejectedError):
            adapter.send_key(handle, wrong, KeyAction.PRESS)
    assert desktop.received == []


# --- place, cover and pictures --------------------------------------------------------------------


def test_a_window_not_yet_shown_at_its_new_size_gets_no_click(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    # Seen on the real desktop: the X server says 1920x1080 while the desktop shows 1280x720.
    handle = handle_of(adapter)
    desktop.shown[desktop.windows[0].xid] = (320, 180, 1280, 720)
    with pytest.raises(InputRejectedError, match="real place and size"):
        adapter.send_pointer(handle, at(), PointerAction.CLICK)
    with pytest.raises(ObservationError, match="real place and size"):
        adapter.capture_client_area(handle)
    assert not [one for one in desktop.received if one[1] == "button"]
    desktop.shown.clear()
    adapter.send_pointer(handle, at(), PointerAction.CLICK)
    assert (MINE, "button", (10, 10)) in desktop.received


def test_a_size_that_changes_on_the_way_stops_the_click(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle, xid = handle_of(adapter), desktop.windows[0].xid
    desktop.before = lambda what: (
        desktop.shown.update({xid: (0, 0, 5, 5)}) if what == "move" else None
    )
    with pytest.raises(InputDeliveryUncertainError, match="no button was pressed"):
        adapter.send_pointer(handle, at(), PointerAction.CLICK)
    assert not [one for one in desktop.received if one[1] == "button"]


def test_a_popup_of_another_program_blocks_the_click_and_the_picture(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    adapter.focus_once(handle)
    desktop.add(300, "popup", override_redirect=True, x=100, y=100, width=50, height=50)
    with pytest.raises(InputRejectedError, match="process 300 lies on top"):
        adapter.send_pointer(handle, at(110, 110), PointerAction.CLICK)
    with pytest.raises(ObservationError, match="covered"):
        adapter.capture_client_area(handle)
    assert not [one for one in desktop.received if one[0] == 300]


@pytest.mark.parametrize("point", [(-1, 5), (1920, 5), (5, 1080)])
def test_a_point_outside_the_window_is_refused(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, point: tuple[int, int]
) -> None:
    with pytest.raises(InputRejectedError):
        adapter.send_pointer(handle_of(adapter), at(*point), PointerAction.CLICK)
    assert desktop.received == []


def test_a_picture_shows_the_window_itself_and_only_the_asked_part(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    whole = adapter.capture_client_area(handle_of(adapter))
    assert (whole.width, whole.height, whole.pixel_format) == (1920, 1080, "RGBA32")
    assert whole.pixels[0] == MINE
    part = adapter.capture_client_area(
        handle_of(adapter, OTHER), Bounds(10, 20, 30, 40, CoordinateSpace.CLIENT)
    )
    assert (part.width, part.height, part.stride) == (30, 40, 120)
    assert part.pixels[0] == OTHER


def test_a_picture_taken_while_windows_change_places_is_thrown_away(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle, thief, tries = handle_of(adapter), desktop.windows[1].xid, []

    def steal_twice(what: str) -> None:
        if what == "picture" and len(tries) < 2:
            tries.append(what)
            desktop.raise_window(thief)

    desktop.before = steal_twice
    assert adapter.capture_client_area(handle).pixels[0] == MINE
    assert len(tries) == 2
    desktop.before = lambda what: desktop.raise_window(thief) if what == "picture" else None
    with pytest.raises(ObservationError, match="changing places"):
        adapter.capture_client_area(handle)


def test_pictures_come_at_most_twice_a_second(desktop: ModelDesktop, tmp_path: Path) -> None:
    now, slept = [0.0], []
    adapter = SelkiesWaylandAdapter(
        links=desktop.links(),
        seat_directory=tmp_path / "seat",
        monotonic_fn=lambda: now[0],
        sleep_fn=slept.append,
    )
    adapter.capture_client_area(handle_of(adapter))
    now[0] = 0.2
    adapter.capture_client_area(handle_of(adapter))
    assert slept == [pytest.approx(0.3)]


# --- the shared seat ------------------------------------------------------------------------------


def test_nothing_stays_open_after_an_action(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    handle = handle_of(adapter)
    adapter.send_key(handle, "a", KeyAction.PRESS)
    assert (desktop.open_devices, desktop.open_witnesses, desktop.open_links) == (0, 0, 0)
    desktop.before = lambda what: desktop.remove(MINE) if what == "key_down" else None
    desktop.records = False
    with pytest.raises(TakeTurnError):
        adapter.send_key(handle, "a", KeyAction.PRESS)
    assert (desktop.open_devices, desktop.open_witnesses, desktop.open_links) == (0, 0, 0)


def test_a_held_key_keeps_the_other_session_out_until_it_is_let_go(
    desktop: ModelDesktop, tmp_path: Path
) -> None:
    first = desktop.adapter(tmp_path / "seat")
    second = desktop.adapter(tmp_path / "seat", seat_timeout_s=0.05)
    mine, other = handle_of(first), handle_of(second, OTHER)
    first.send_key(mine, "shift", KeyAction.DOWN)
    with pytest.raises(SeatBusyError):
        second.send_key(other, "a", KeyAction.PRESS)
    first.send_key(mine, "b", KeyAction.PRESS)
    first.let_go(mine)
    assert desktop.down == set()
    second.send_key(other, "a", KeyAction.PRESS)
    assert (desktop.keys_of(MINE), desktop.keys_of(OTHER)) == ("B", "a")
    first.send_key(mine, "shift", KeyAction.UP)  # already up: said, not guessed
    receipt = first.take_receipt()
    assert receipt is not None and receipt.status == "nothing_held"


def test_two_sessions_type_whole_texts_and_take_turns(
    desktop: ModelDesktop, tmp_path: Path
) -> None:
    order: list[int] = []
    together = threading.Barrier(2)

    def work(pid: int, text: str) -> None:
        adapter = desktop.adapter(tmp_path / "seat")
        handle = handle_of(adapter, pid)

        async def rounds() -> None:
            together.wait(60)
            for _ in range(8):
                async with adapter.seat_sequence():
                    order.append(pid)
                    await asyncio.sleep(0.02)  # long enough for the other one to queue up
                    for char in text:
                        adapter.send_key(handle, char, KeyAction.PRESS)
                        await asyncio.sleep(0)

        asyncio.run(rounds())

    threads = [
        threading.Thread(target=work, args=(pid, text))
        for pid, text in ((MINE, "ab"), (OTHER, "xy"))
    ]
    for one in threads:
        one.start()
    for one in threads:
        one.join(60)
    assert desktop.keys_of(MINE) == "ab" * 8
    assert desktop.keys_of(OTHER) == "xy" * 8
    both = [what for _who, kind, what in desktop.received if kind == "key"]
    assert {"".join(map(str, both[i : i + 2])) for i in range(0, 32, 2)} == {"ab", "xy"}
    assert len(set(order[:6])) == 2, "one session kept the seat to itself"


def _hold_seat(directory: str, ready: Any) -> None:
    from taketurn.window.adapters.selkies_seat import Seat

    with Seat(Path(directory), holding=lambda: False, leave=lambda: None).action():
        ready.set()
        time.sleep(60)


def test_a_killed_process_gives_the_seat_back(desktop: ModelDesktop, tmp_path: Path) -> None:
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    holder = context.Process(target=_hold_seat, args=(str(tmp_path / "seat"), ready), daemon=True)
    holder.start()
    assert ready.wait(60)
    adapter = desktop.adapter(tmp_path / "seat", seat_timeout_s=0.1)
    with pytest.raises(SeatBusyError):
        adapter.send_key(handle_of(adapter), "a", KeyAction.PRESS)
    holder.kill()
    holder.join(60)
    patient = desktop.adapter(tmp_path / "seat")
    patient.send_key(handle_of(patient), "a", KeyAction.PRESS)
    assert desktop.keys_of(MINE) == "a"


def test_a_cancelled_wait_leaves_the_queue(desktop: ModelDesktop, tmp_path: Path) -> None:
    first, second = desktop.adapter(tmp_path / "seat"), desktop.adapter(tmp_path / "seat")

    async def scene() -> None:
        async with first.seat_sequence():
            waiting = asyncio.ensure_future(second.seat_sequence().__aenter__())
            await asyncio.sleep(0.05)
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting

    asyncio.run(scene())
    second.send_key(handle_of(second, OTHER), "a", KeyAction.PRESS)
    assert desktop.keys_of(OTHER) == "a"


@pytest.mark.skipif(sys.platform == "win32", reason="ENVIRONMENT_LIMITED:platform - file modes")
def test_a_seat_directory_that_others_can_change_is_refused(
    desktop: ModelDesktop, tmp_path: Path
) -> None:
    seat = tmp_path / "seat"
    seat.mkdir()
    seat.chmod(0o777)
    adapter = desktop.adapter(seat)
    with pytest.raises(TakeTurnError, match="can be changed by other users"):
        adapter.send_key(handle_of(adapter), "a", KeyAction.PRESS)
    assert desktop.received == []


# --- the contract ---------------------------------------------------------------------------------


def test_the_contract_is_plain_json_and_names_real_error_codes(
    adapter: SelkiesWaylandAdapter,
) -> None:
    import taketurn.errors as errors

    contract = json.loads(json.dumps(adapter.capability_contract()))
    known = {getattr(errors, name).code for name in errors.__all__}
    delivery = contract["delivery"]
    assert set(delivery["nothing_sent"]) | {delivery["sent_but_unproven"]} <= known | {"TT-015"}
    assert contract["fallback"] == "none"
    assert contract["helpers"] == {"processes_started": 0}
    for one in contract["unsupported"]:
        with pytest.raises(CapabilityUnavailableError) as caught:
            adapter.require_capability(one["capability"])
        assert caught.value.code == one["code"]
        assert caught.value.recovery_hint == one["recovery"]


def test_the_local_api_is_asked_directly_whatever_the_proxy_settings_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import http.server

    from taketurn.window.adapters.base import WindowAdapterError
    from taketurn.window.adapters.selkies_cu import CuClient

    asked: list[str] = []

    class Answer(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            asked.append(self.path)
            self.rfile.read(int(self.headers["Content-Length"]))
            if self.path.endswith("record_stop"):
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"active": false}')

        def log_message(self, *_args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("NO_PROXY", raising=False)
        client = CuClient(f"http://127.0.0.1:{server.server_port}")
        assert client.record_status() == {"active": False}
        with pytest.raises(WindowAdapterError):
            client.record_stop()
        assert asked == ["/record_status", "/record_stop"], "a redirect is not followed"
    finally:
        server.shutdown()
        server.server_close()


# --- found by the independent reviews -------------------------------------------------------------


def test_a_dialog_of_the_same_program_is_not_taken_for_the_window(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle, main = handle_of(adapter), desktop.windows[0]
    dialog = desktop.add(MINE, "dialog", x=100, y=100, width=400, height=300)
    desktop.dialog_of[dialog.xid] = main.xid
    with pytest.raises(ObservationError, match="another window of the same program"):
        adapter.capture_client_area(handle)
    with pytest.raises(InputRejectedError, match="another window of the same program"):
        adapter.send_pointer(handle, at(200, 200), PointerAction.CLICK)
    assert not [one for one in desktop.received if one[1] == "button"]
    adapter.send_pointer(handle, at(5, 5), PointerAction.CLICK)  # beside the dialog
    adapter.send_key(handle, "a", KeyAction.PRESS)
    assert desktop.keys_of(MINE) == "a"
    own = next(one.handle for one in adapter.enumerate_windows() if one.title == "dialog")
    adapter.send_pointer(own, at(10, 10), PointerAction.CLICK)
    assert (MINE, "button", (110, 110)) in desktop.received


def test_input_that_goes_to_a_dialog_at_the_last_moment_is_misdelivered(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    dialog = desktop.add(MINE, "dialog", x=100, y=100, width=400, height=300)
    desktop.before = lambda what: desktop.raise_window(dialog.xid) if what == "key_down" else None
    with pytest.raises(InputDeliveryUncertainError, match="another window of process"):
        adapter.send_key(handle, "a", KeyAction.PRESS)


def test_a_menu_of_the_program_itself_belongs_to_the_window(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    adapter.focus_once(handle)
    desktop.add(MINE, "menu", override_redirect=True, x=100, y=100, width=50, height=50)
    adapter.send_pointer(handle, at(110, 110), PointerAction.CLICK)
    assert adapter.capture_client_area(handle).pixels[0] == MINE


@pytest.mark.parametrize("what", ["drag", "hotkey"])
def test_an_action_that_breaks_off_leaves_nothing_pressed(
    desktop: ModelDesktop, tmp_path: Path, what: str
) -> None:
    first = desktop.adapter(tmp_path / "seat")
    second = desktop.adapter(tmp_path / "seat", seat_timeout_s=0.05)
    mine, other = handle_of(first), handle_of(second, OTHER)
    with pytest.raises(InputDeliveryUncertainError) as caught:
        with first.input_batch(mine, what):
            if what == "drag":
                first.send_pointer(mine, at(5, 5), PointerAction.DOWN)
                first.send_pointer(mine, at(5000, 5), PointerAction.MOVE)
            else:
                first.send_key(mine, "ctrl", KeyAction.DOWN)
                first.send_key(mine, "ctrl", KeyAction.DOWN)
    assert caught.value.status == "partial"
    assert desktop.down == set() and desktop.buttons == 0
    second.send_key(other, "a", KeyAction.PRESS)
    assert desktop.keys_of(OTHER) == "a"


def test_what_was_held_before_a_failed_action_stays_held(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    adapter.send_key(handle, "shift", KeyAction.DOWN)
    with pytest.raises(InputDeliveryUncertainError):
        with adapter.input_batch(handle, "hotkey"):
            adapter.send_key(handle, "ctrl", KeyAction.DOWN)
            adapter.send_key(handle, "ctrl", KeyAction.DOWN)
    assert desktop.down == {FIRST_KEYCODE}
    adapter.send_key(handle, "a", KeyAction.PRESS)
    assert desktop.keys_of(MINE) == "A"
    adapter.let_go(handle)
    assert desktop.down == set()


def test_a_release_goes_to_the_window_that_got_the_press(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    adapter.send_key(handle, "a", KeyAction.DOWN)
    desktop.raise_window(desktop.windows[0].xid)
    assert desktop.with_focus().pid == OTHER  # type: ignore[union-attr]
    adapter.send_key(handle, "a", KeyAction.UP)
    assert not [one for one in desktop.received if one[0] == OTHER]


def test_a_release_that_went_elsewhere_is_not_called_delivered(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None
) -> None:
    handle = handle_of(adapter)
    adapter.send_key(handle, "a", KeyAction.DOWN)
    desktop.raise_window(desktop.windows[0].xid)
    desktop.focus_works = False
    adapter.send_key(handle, "a", KeyAction.UP)
    receipt = adapter.take_receipt()
    assert receipt is not None
    assert (receipt.status, receipt.recipient_pid, receipt.released_to) == (
        "released_elsewhere",
        None,
        OTHER,
    )
    assert desktop.down == set()


def test_a_button_is_let_go_at_the_point_that_was_asked_for(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    adapter.send_pointer(handle, at(10, 10), PointerAction.DOWN)
    adapter.send_pointer(handle, at(60, 50), PointerAction.UP)
    assert (MINE, "button_up", (60, 50)) in desktop.received
    adapter.send_pointer(handle, at(10, 10), PointerAction.DOWN)
    with pytest.raises(InputDeliveryUncertainError, match="let go where the pointer was"):
        adapter.send_pointer(handle, at(5000, 50), PointerAction.UP)
    assert desktop.buttons == 0


def test_a_held_key_never_reaches_another_session_of_the_same_adapter(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    mine, other = handle_of(adapter), handle_of(adapter, OTHER)
    adapter.send_key(mine, "a", KeyAction.DOWN)
    with pytest.raises(SeatBusyError):
        adapter.capture_client_area(other)
    assert adapter.focus_once(other) is False
    with pytest.raises(SeatBusyError):
        adapter.refuse_while_held()
    assert desktop.with_focus().pid == MINE  # type: ignore[union-attr]
    adapter.send_key(mine, "a", KeyAction.UP)
    assert adapter.focus_once(other) is True


def test_a_waiting_release_finds_the_seat_that_its_own_session_kept(
    desktop: ModelDesktop, tmp_path: Path
) -> None:
    adapter = desktop.adapter(tmp_path / "seat", seat_timeout_s=20.0)
    handle = handle_of(adapter)
    adapter.send_key(handle, "shift", KeyAction.DOWN)
    inside, errors = threading.Event(), list[BaseException]()

    def release() -> None:
        inside.wait(20)
        try:
            adapter.send_key(handle, "shift", KeyAction.UP)
        except BaseException as exc:
            errors.append(exc)

    other = threading.Thread(target=release)
    other.start()

    async def sequence() -> None:
        async with adapter.seat_sequence():
            inside.set()
            await asyncio.sleep(0.2)

    asyncio.run(sequence())
    other.join(30)
    assert errors == [] and desktop.down == set()


def test_closing_a_session_closes_its_connections(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    handle = handle_of(adapter)
    adapter.send_key(handle, "a", KeyAction.PRESS)
    assert adapter.is_alive(handle)
    adapter.let_go(handle)
    assert (desktop.open_devices, desktop.open_witnesses, desktop.open_links) == (0, 0, 0)


def test_an_answer_that_makes_no_sense_is_a_plain_refusal(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    import struct

    from taketurn.window.adapters.base import WindowAdapterError
    from tests.helpers.selkies_model import ModelServer

    handle = handle_of(adapter)

    def broken(_self: object) -> int:
        raise struct.error("too short")

    monkeypatch.setattr(ModelServer, "active_window", broken)
    with pytest.raises(WindowAdapterError, match="Nothing was sent"):
        adapter.send_key(handle, "a", KeyAction.PRESS)


def test_a_release_without_a_point_happens_where_the_pointer_is(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    from types import SimpleNamespace

    from taketurn.window.target._ops import _make_pointer_handler

    handle = handle_of(adapter)
    target = SimpleNamespace(_adapter=adapter, _handle=handle)
    adapter.send_pointer(handle, at(300, 200), PointerAction.DOWN)
    _make_pointer_handler(PointerAction.UP, "pointer_up")(target, {"button": "left"})  # type: ignore[arg-type]
    assert (MINE, "button_up", (300, 200)) in desktop.received
    adapter.send_pointer(handle, at(300, 200), PointerAction.DOWN)
    _make_pointer_handler(PointerAction.UP, "pointer_up")(target, {"x": 0, "y": 0})  # type: ignore[arg-type]
    assert (MINE, "button_up", (0, 0)) in desktop.received


def test_a_button_is_let_go_even_when_the_desktop_does_not_answer(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    from taketurn.window.adapters.base import WindowAdapterError
    from tests.helpers.selkies_model import ModelServer

    handle = handle_of(adapter)
    adapter.send_pointer(handle, at(5, 5), PointerAction.DOWN)

    def silent(_self: object) -> tuple[int, int, int, int]:
        raise OSError("no answer")

    monkeypatch.setattr(ModelServer, "pointer", silent)
    with pytest.raises(WindowAdapterError):
        adapter.send_pointer(handle, at(5, 5), PointerAction.UP)
    assert desktop.buttons == 0


def test_a_release_after_the_sequence_is_over_gives_the_seat_back(
    desktop: ModelDesktop, tmp_path: Path
) -> None:
    first = desktop.adapter(tmp_path / "seat")
    second = desktop.adapter(tmp_path / "seat", seat_timeout_s=0.05)
    mine, other = handle_of(first), handle_of(second, OTHER)

    async def cancelled_twice() -> None:
        over = asyncio.Event()

        async def clean_up() -> None:
            await over.wait()
            first.send_key(mine, "a", KeyAction.UP)

        async with first.seat_sequence():
            first.send_key(mine, "a", KeyAction.DOWN)
            late = asyncio.ensure_future(clean_up())  # it inherits the seat of the sequence
            await asyncio.sleep(0)
        with pytest.raises(SeatBusyError):
            second.send_key(other, "b", KeyAction.PRESS)
        over.set()
        await late

    asyncio.run(cancelled_twice())
    second.send_key(other, "b", KeyAction.PRESS)
    assert desktop.keys_of(OTHER) == "b" and desktop.down == set()


def test_a_focus_that_the_desktop_gave_only_halfway_is_finished(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter
) -> None:
    # Seen on a busy desktop: it calls the window focused, and the X server gives nobody the keys.
    handle = handle_of(adapter)
    desktop.half_focused = True
    adapter.send_key(handle, "a", KeyAction.PRESS)
    assert desktop.keys_of(MINE) == "a"
    assert [one for one in desktop.log if one.startswith("set_input_focus")] == [
        f"set_input_focus {desktop.windows[-1].xid:x}"
    ]


@pytest.mark.parametrize("why", ["another window has it", "the window takes it by itself"])
def test_a_focus_is_never_taken_by_force(
    desktop: ModelDesktop, adapter: SelkiesWaylandAdapter, quick: None, why: str
) -> None:
    if why == "another window has it":
        desktop.focus_works = False
    else:
        desktop.half_focused, desktop.mendable = True, False
    with pytest.raises(WindowFocusError):
        adapter.send_key(handle_of(adapter), "a", KeyAction.PRESS)
    assert not [one for one in desktop.log if one.startswith("set_input_focus")]
    assert desktop.received == []
