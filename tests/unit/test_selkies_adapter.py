"""Headless TDD red-phase unit tests for the Selkies S1 Wayland adapter.

Covers FR-1 (loopback-only Computer Use API client and transport error mapping),
IR-S-004 (host-wide input lock serialization and exception release),
FR-2 (recorded xwininfo -root -tree enumeration parsing into stable identities
with geometry), and D1 capability refusals (recording tap, audio, accessibility
tree).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from taketurn.errors import CapabilityUnavailableError, TakeTurnError
from taketurn.window.adapters.base import KeyAction

# Recorded xwininfo -root -tree output from tt-wayland on DISPLAY=:0
# (per docs/evidence/stage-1/selkies-s0-discovery.md).
RECORDED_XWININFO_TREE = """\
xwininfo: Window id: 0x240 (the root window) (has no name)

  Root window id: 0x240 (the root window) (has no name)
  Parent window id: 0x0 (none)
     4 children:
     0x200004 "wlroots wm": ()  10x10+-100+-100  +-100+-100
     0x400001 "foot": ("foot" "foot")  960x540+120+80  +120+80
     0x600007 "2048": ("pygame" "pygame")  700x800+300+100  +300+100
     0x200001 (has no name): ()  1x1+-1+-1  +-1+-1
"""


# ---------------------------------------------------------------------------
# 1. Loopback refusal (FR-1, QAC-2.1000006)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 2. Connection refusal mapping (FR-1)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 3. Host-wide input lock (IR-S-004, QAC-2.1000007)
# ---------------------------------------------------------------------------


def test_host_wide_input_lock_serializes_concurrent_dispatchers(tmp_path: Path) -> None:
    """Two concurrent threads sharing the same storage root lock file never overlap."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    events: list[tuple[str, str]] = []
    events_lock = threading.Lock()
    entered_first = threading.Event()
    errors: list[BaseException] = []

    def make_transport(worker_id: str) -> Any:
        def _transport(*args: Any, **kwargs: Any) -> dict[str, Any]:
            with events_lock:
                events.append(("enter", worker_id))
            entered_first.set()
            # Hold the critical section briefly so a second thread would overlap if unlocked.
            time.sleep(0.05)
            with events_lock:
                events.append(("exit", worker_id))
            return {"result": "ok"}

        return _transport

    adapter_a = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=make_transport("A"),
    )
    adapter_b = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=make_transport("B"),
    )

    def run_worker(adapter: Any, key: str) -> None:
        try:
            adapter.send_key("0x600007", key, KeyAction.PRESS)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    # Act
    thread_a = threading.Thread(target=run_worker, args=(adapter_a, "Left"))
    thread_b = threading.Thread(target=run_worker, args=(adapter_b, "Right"))
    thread_a.start()
    entered_first.wait(timeout=2.0)
    thread_b.start()
    thread_a.join(timeout=5.0)
    thread_b.join(timeout=5.0)

    # Assert
    assert errors == [], f"Unexpected worker errors: {errors!r}"
    assert len(events) == 4, f"Expected 4 enter/exit events, got {events!r}"
    assert events[0][0] == "enter" and events[1] == (
        "exit",
        events[0][1],
    ), f"Concurrent dispatches overlapped: {events!r}"
    assert events[2][0] == "enter" and events[3] == (
        "exit",
        events[2][1],
    ), f"Concurrent dispatches overlapped: {events!r}"


def test_host_wide_input_lock_is_released_after_failing_dispatch(tmp_path: Path) -> None:
    """When a dispatch raises, the host-wide lock is released in finally so the next succeeds."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    call_count = 0

    def flaky_transport(*args: Any, **kwargs: Any) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("injected transport failure")
        return {"result": "ok"}

    adapter_failing = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=flaky_transport,
    )
    adapter_next = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=flaky_transport,
    )

    # Act
    with pytest.raises((TakeTurnError, RuntimeError)):
        adapter_failing.send_key("0x600007", "Up", KeyAction.PRESS)

    # Subsequent dispatch on a second adapter instance must acquire the lock and succeed.
    adapter_next.send_key("0x600007", "Down", KeyAction.PRESS)

    # Assert
    assert call_count == 2


# ---------------------------------------------------------------------------
# 4. Window enumeration parsing (FR-2)
# ---------------------------------------------------------------------------


def test_enumeration_parses_recorded_xwininfo_listing_into_stable_identities_with_geometry() -> (
    None
):
    """Recorded xwininfo -root -tree output parses into stable WindowInfo identities + geometry."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import parse_xwininfo_tree

    # Act
    first_pass = parse_xwininfo_tree(RECORDED_XWININFO_TREE)
    second_pass = parse_xwininfo_tree(RECORDED_XWININFO_TREE)

    # Assert
    titles = {w.title: w for w in first_pass}
    assert "2048" in titles, f"Expected '2048' window in {first_pass!r}"
    assert "foot" in titles, f"Expected 'foot' window in {first_pass!r}"

    game_win = titles["2048"]
    assert game_win.handle == "0x600007"
    assert game_win.client_size.width == 700
    assert game_win.client_size.height == 800

    # Stability: repeated parses produce identical handles in identical order.
    assert [w.handle for w in first_pass] == [w.handle for w in second_pass]


# ---------------------------------------------------------------------------
# 5. Capability refusals (D1, QAC-2.1000009)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 6. Code-review repair regression tests (CRITICAL / HIGH / MEDIUM findings)
# ---------------------------------------------------------------------------


def _make_minimal_png(
    width: int,
    height: int,
    color_type: int,
    raw_rows: bytes,
) -> bytes:
    """Build a valid 8-bit PNG byte stream for unit testing _decode_png_rgba."""
    import struct
    import zlib

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    idat = zlib.compress(raw_rows)
    return (
        b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    )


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


def test_send_key_empty_raises_input_rejected_error_not_type_error(tmp_path: Path) -> None:
    """RF-0583f7bc4376cf9855a2: empty key raises InputRejectedError with real constructor."""
    from taketurn.errors import InputRejectedError
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
    )
    with pytest.raises(InputRejectedError) as exc_info:
        adapter.send_key("0x600007", "", KeyAction.PRESS)
    assert exc_info.value.code == "TT-013"


def test_get_bounds_returns_bounds_pair_with_client_and_window(tmp_path: Path) -> None:
    """RF-dee27dfc6d020737420c: get_bounds returns BoundsPair(client=..., window=...)."""
    from taketurn.window.adapters.base import BoundsPair
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter
    from taketurn.window.models import CoordinateSpace

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        command_runner=lambda argv, env: RECORDED_XWININFO_TREE if argv[0] == "xwininfo" else "",
    )
    pair = adapter.get_bounds("0x600007")
    assert isinstance(pair, BoundsPair)
    assert pair.window.x == 300 and pair.window.y == 100
    assert pair.window.width == 700 and pair.window.height == 800
    assert pair.window.space is CoordinateSpace.SCREEN
    assert pair.client.x == 0 and pair.client.y == 0
    assert pair.client.width == 700 and pair.client.height == 800
    assert pair.client.space is CoordinateSpace.CLIENT


def test_send_key_and_send_pointer_dispatch_enum_actions_and_scroll_delta(tmp_path: Path) -> None:
    """RF-abdfbca0afdd27a3fedf & RF-f4d5920ee7f4fde5e337: enum dispatch + scroll_delta."""
    from taketurn.window.adapters.base import PointerAction, ScreenPoint
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    recorded: list[dict[str, Any]] = []

    def recording_transport(_url: str, payload: dict[str, Any], _timeout: float) -> dict[str, Any]:
        recorded.append(payload)
        return {"result": "ok"}

    adapter = SelkiesWaylandAdapter(storage_root=tmp_path, cu_transport=recording_transport)
    pt = ScreenPoint(x=150, y=250)

    adapter.send_key("0x600007", "Return", KeyAction.DOWN)
    adapter.send_key("0x600007", "Return", KeyAction.PRESS)
    adapter.send_pointer("0x600007", pt, PointerAction.MOVE)
    adapter.send_pointer("0x600007", pt, PointerAction.DOWN)
    adapter.send_pointer("0x600007", pt, PointerAction.UP)
    adapter.send_pointer("0x600007", pt, PointerAction.DOUBLE_CLICK)
    adapter.send_pointer("0x600007", pt, PointerAction.SCROLL, scroll_delta=-3)
    adapter.send_pointer("0x600007", pt, PointerAction.CLICK, button="right")

    actions = [p["action"] for p in recorded]
    assert actions == [
        "hold_key",
        "key",
        "mouse_move",
        "left_mouse_down",
        "left_mouse_up",
        "double_click",
        "scroll",
        "right_click",
    ]
    assert recorded[6]["scroll_direction"] == "down"
    assert recorded[6]["scroll_amount"] == 3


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


def test_host_input_lock_timeout_raises_window_adapter_error(tmp_path: Path) -> None:
    """RF-8368083ee91aec04c41c: lock acquisition is bounded and raises WindowAdapterError on timeout."""
    from taketurn.window.adapters.base import WindowAdapterError
    from taketurn.window.adapters.selkies_wayland import _acquire_host_input_lock

    lock_path = tmp_path / "selkies-input.lock"
    acquired = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with _acquire_host_input_lock(lock_path, timeout_s=2.0):
            acquired.set()
            release.wait(timeout=2.0)

    t = threading.Thread(target=holder)
    t.start()
    try:
        assert acquired.wait(timeout=2.0)
        with pytest.raises(WindowAdapterError):
            with _acquire_host_input_lock(lock_path, timeout_s=0.05):
                pass
    finally:
        release.set()
        t.join(timeout=2.0)


def test_enumeration_resolves_real_pid_via_xprop_and_does_not_fabricate_pid_1(
    tmp_path: Path,
) -> None:
    """RF-3453c1a2b95f7868de64: real PID resolved from xprop; unknown PIDs never match process_id=1."""
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter
    from taketurn.window.models import WindowSelector

    def fake_runner(argv: list[str], env: dict[str, str]) -> str:
        if argv[0] == "xwininfo":
            return RECORDED_XWININFO_TREE
        if argv[0] == "xprop" and "0x600007" in argv:
            return "_NET_WM_PID(CARDINAL) = 4242\n"
        return "_NET_WM_PID:  not found.\n"

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        command_runner=fake_runner,
    )
    windows = adapter.enumerate_windows()
    by_title = {w.title: w for w in windows}
    assert by_title["2048"].process_id == 4242
    assert by_title["foot"].process_id != 1

    assert len(adapter.enumerate_windows(WindowSelector(process_id=4242))) == 1
    assert adapter.enumerate_windows(WindowSelector(process_id=1)) == []


def test_capture_client_area_enforces_rate_limit_and_rejects_unknown_handle(
    tmp_path: Path,
) -> None:
    """RF-ffa0173a44670bdd1e1b & RF-bb0caaaf0b9b1d8c795b: rate pacing and WindowNotFoundError."""
    import base64

    from taketurn.errors import WindowNotFoundError
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    # 4x4 RGBA PNG (filter=0 per row)
    raw_rows = b"".join(b"\x00" + (b"\x10\x20\x30\xff" * 4) for _ in range(4))
    png_b64 = base64.b64encode(_make_minimal_png(4, 4, 6, raw_rows)).decode("ascii")

    now = [100.0]
    sleeps: list[float] = []

    def fake_monotonic() -> float:
        return now[0]

    def fake_sleep(dt: float) -> None:
        sleeps.append(dt)
        now[0] += dt

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"data": png_b64},
        command_runner=lambda argv, env: RECORDED_XWININFO_TREE if argv[0] == "xwininfo" else "",
        frame_fallback_fps=2.0,
        monotonic_fn=fake_monotonic,
        sleep_fn=fake_sleep,
    )

    with pytest.raises(WindowNotFoundError):
        adapter.capture_client_area("0xdeadbeef")

    adapter.capture_client_area("0x600007")
    now[0] += 0.1  # only 0.1s elapsed; 2 fps requires 0.5s interval
    adapter.capture_client_area("0x600007")
    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(0.4, abs=1e-6)


def test_is_alive_and_is_renderable_refresh_enumeration(tmp_path: Path) -> None:
    """RF-b666f846d294622a46ba: is_alive/is_renderable reflect newly appeared and closed windows."""
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    listing = [""]

    def runner(argv: list[str], env: dict[str, str]) -> str:
        return listing[0] if argv[0] == "xwininfo" else ""

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        command_runner=runner,
    )
    assert adapter.is_alive("0x600007") is False
    assert adapter.is_renderable("0x600007") is False

    listing[0] = RECORDED_XWININFO_TREE
    assert adapter.is_alive("0x600007") is True
    assert adapter.is_renderable("0x600007") is True

    listing[0] = ""
    assert adapter.is_alive("0x600007") is False
    assert adapter.is_renderable("0x600007") is False


def test_dpi_scale_and_monitor_of_check_handle_liveness_and_parse_root_geometry(
    tmp_path: Path,
) -> None:
    """RF-39ca6dc4096d5df1cd77: dpi_scale/monitor_of validate handle and use root geometry."""
    from taketurn.errors import WindowNotFoundError
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    tree_with_root = (
        "xwininfo: Window id: 0x240 (the root window) 1280x720+0+0\n"
        '     0x600007 "2048": ("pygame" "pygame")  700x800+300+100  +300+100\n'
    )
    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        command_runner=lambda argv, env: tree_with_root if argv[0] == "xwininfo" else "",
    )

    with pytest.raises(WindowNotFoundError):
        adapter.dpi_scale("0xdeadbeef")
    with pytest.raises(WindowNotFoundError):
        adapter.monitor_of("0xdeadbeef")

    assert adapter.dpi_scale("0x600007") == 1.0
    mon = adapter.monitor_of("0x600007")
    assert mon.bounds.width == 1280
    assert mon.bounds.height == 720


def test_decode_png_rgba_validates_bounds_maps_zlib_error_and_decodes_all_color_types() -> None:
    """RF-5d37aa50e8ead193ff43 & RF-ba4a890d9076a250ca9c: PNG bounds, zlib error, vectorized decode."""
    import struct

    from taketurn.errors import ObservationError
    from taketurn.window.adapters.selkies_wayland import _decode_png_rgba

    # Truncated chunk length past EOF -> ObservationError
    truncated = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4s", 9999, b"IHDR") + b"\x00" * 20
    with pytest.raises(ObservationError):
        _decode_png_rgba(truncated)

    # Corrupt zlib stream inside IDAT -> ObservationError
    ihdr_data = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
    bad_png = (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I4s", len(ihdr_data), b"IHDR")
        + ihdr_data
        + b"\x00\x00\x00\x00"
        + struct.pack(">I4s", 4, b"IDAT")
        + b"junk"
        + b"\x00\x00\x00\x00"
    )
    with pytest.raises(ObservationError):
        _decode_png_rgba(bad_png)

    # Color type 2 (RGB), 0 (grayscale), 4 (grayscale+alpha)
    rgb_png = _make_minimal_png(2, 1, 2, b"\x00\x01\x02\x03\x04\x05\x06")
    w, h, rgba = _decode_png_rgba(rgb_png)
    assert (w, h) == (2, 1)
    assert rgba == bytes([1, 2, 3, 255, 4, 5, 6, 255])

    gray_png = _make_minimal_png(2, 1, 0, b"\x00\x11\x22")
    w, h, rgba = _decode_png_rgba(gray_png)
    assert rgba == bytes([0x11, 0x11, 0x11, 255, 0x22, 0x22, 0x22, 255])

    ga_png = _make_minimal_png(2, 1, 4, b"\x00\x10\x80\x20\x40")
    w, h, rgba = _decode_png_rgba(ga_png)
    assert rgba == bytes([0x10, 0x10, 0x10, 0x80, 0x20, 0x20, 0x20, 0x40])


def test_capability_profile_documents_capture_gdi_token_mapping(tmp_path: Path) -> None:
    """RF-6a8483666547cf13ec34: capability_profile notes explain CAPTURE_GDI -> CU 2 fps fallback."""
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
    )
    profile = adapter.capability_profile()
    assert profile.backend == "selkies-wayland"
    joined_notes = " ".join(profile.notes)
    assert "CAPTURE_GDI" in joined_notes
    assert "IR-S-033" in joined_notes


# ---------------------------------------------------------------------------
# 7. Xwayland DISPLAY resolution (host env, ":0" fallback, explicit override)
# ---------------------------------------------------------------------------


def _make_recording_runner(
    recorded_envs: list[dict[str, str]],
) -> Any:
    def _runner(argv: list[str], env: dict[str, str]) -> str:
        recorded_envs.append(dict(env))
        if argv and argv[0] == "xwininfo":
            return RECORDED_XWININFO_TREE
        return ""

    return _runner


def test_x_env_uses_host_display_when_display_arg_omitted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When display is omitted and host DISPLAY is set, Xwayland commands inherit it."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    monkeypatch.setenv("DISPLAY", ":1")
    recorded_envs: list[dict[str, str]] = []
    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        command_runner=_make_recording_runner(recorded_envs),
    )

    # Act
    adapter.enumerate_windows()

    # Assert
    assert recorded_envs, "Expected command_runner to be invoked by enumerate_windows()"
    assert (
        recorded_envs[0]["DISPLAY"] == ":1"
    ), f"Expected DISPLAY=':1', got {recorded_envs[0]['DISPLAY']!r}"


@pytest.mark.parametrize("env_display", [None, "", "   "])
def test_x_env_falls_back_to_default_display_when_env_unset_or_blank(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env_display: str | None,
) -> None:
    """When display is omitted and host DISPLAY is unset or blank, fall back to ':0'."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    if env_display is None:
        monkeypatch.delenv("DISPLAY", raising=False)
    else:
        monkeypatch.setenv("DISPLAY", env_display)
    recorded_envs: list[dict[str, str]] = []
    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        command_runner=_make_recording_runner(recorded_envs),
    )

    # Act
    adapter.enumerate_windows()

    # Assert
    assert recorded_envs, "Expected command_runner to be invoked by enumerate_windows()"
    assert (
        recorded_envs[0]["DISPLAY"] == ":0"
    ), f"Expected DISPLAY=':0', got {recorded_envs[0]['DISPLAY']!r}"


def test_x_env_explicit_display_arg_overrides_host_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """An explicit display constructor argument overrides host DISPLAY."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import SelkiesWaylandAdapter

    monkeypatch.setenv("DISPLAY", ":1")
    recorded_envs: list[dict[str, str]] = []
    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        display=":2",
        command_runner=_make_recording_runner(recorded_envs),
    )

    # Act
    adapter.enumerate_windows()

    # Assert
    assert recorded_envs, "Expected command_runner to be invoked by enumerate_windows()"
    assert (
        recorded_envs[0]["DISPLAY"] == ":2"
    ), f"Expected DISPLAY=':2', got {recorded_envs[0]['DISPLAY']!r}"


def test_none_process_id_uses_unknown_pid_sentinel_without_type_error(tmp_path: Path) -> None:
    """When a Selkies window reports no process id (None), use _UNKNOWN_PID_SENTINEL with pid_known=False."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import (
        _UNKNOWN_PID_SENTINEL,
        SelkiesWaylandAdapter,
        _parse_xwininfo_entries,
    )

    recorded_envs: list[dict[str, str]] = []
    adapter = SelkiesWaylandAdapter(
        storage_root=tmp_path,
        cu_transport=lambda *a, **kw: {"result": "ok"},
        command_runner=_make_recording_runner(recorded_envs),
    )

    # Act
    parsed_entries = _parse_xwininfo_entries(
        RECORDED_XWININFO_TREE,
        pid_resolver=lambda _handle: None,
    )
    enumerated_windows = adapter.enumerate_windows()

    # Assert
    assert parsed_entries, "Expected non-empty parsed entries for RECORDED_XWININFO_TREE"
    for entry in parsed_entries:
        assert entry.pid_known is False, f"Expected pid_known=False, got {entry!r}"
        assert (
            entry.info.process_id == _UNKNOWN_PID_SENTINEL
        ), f"Expected process_id={_UNKNOWN_PID_SENTINEL}, got {entry.info.process_id!r}"

    by_title = {window.title: window for window in enumerated_windows}
    assert "2048" in by_title, f"Expected '2048' window in {enumerated_windows!r}"
    assert (
        by_title["2048"].process_id == _UNKNOWN_PID_SENTINEL
    ), f"Expected process_id={_UNKNOWN_PID_SENTINEL}, got {by_title['2048'].process_id!r}"


@pytest.mark.parametrize("resolved_pid", [None, 0, -1, -42])
def test_parse_xwininfo_entries_maps_none_or_non_positive_pid_to_sentinel(
    resolved_pid: int | None,
) -> None:
    """_parse_xwininfo_entries maps None, 0, or negative pid_resolver values to _UNKNOWN_PID_SENTINEL."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import (
        _UNKNOWN_PID_SENTINEL,
        _parse_xwininfo_entries,
    )

    # Act
    entries = _parse_xwininfo_entries(
        RECORDED_XWININFO_TREE,
        pid_resolver=lambda _handle: resolved_pid,
    )

    # Assert
    assert entries, "Expected non-empty parsed entries for RECORDED_XWININFO_TREE"
    for entry in entries:
        assert (
            entry.pid_known is False
        ), f"Expected pid_known=False for resolved_pid={resolved_pid!r}, got {entry!r}"
        assert entry.info.process_id == _UNKNOWN_PID_SENTINEL, (
            f"Expected process_id={_UNKNOWN_PID_SENTINEL} for resolved_pid={resolved_pid!r}, "
            f"got {entry.info.process_id!r}"
        )


def test_parse_xwininfo_entries_preserves_positive_pid_with_pid_known_true() -> None:
    """_parse_xwininfo_entries preserves a positive pid_resolver result and sets pid_known=True."""
    # Arrange
    from taketurn.window.adapters.selkies_wayland import _parse_xwininfo_entries

    expected_pid = 4242

    # Act
    entries = _parse_xwininfo_entries(
        RECORDED_XWININFO_TREE,
        pid_resolver=lambda _handle: expected_pid,
    )

    # Assert
    assert entries, "Expected non-empty parsed entries for RECORDED_XWININFO_TREE"
    for entry in entries:
        assert (
            entry.pid_known is True
        ), f"Expected pid_known=True for resolved_pid={expected_pid}, got {entry!r}"
        assert (
            entry.info.process_id == expected_pid
        ), f"Expected process_id={expected_pid}, got {entry.info.process_id!r}"
