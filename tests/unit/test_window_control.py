"""Red-phase unit tests for WindowController (Phase 3 Sprint 2 Task 4).















Covers UT-2.1, UT-2.2, UT-2.5, UT-2.6, UT-2.7, UT-2.14, UT-2.19, UT-2.20,







ownership refusals, error wrapping, wait clock-only, double-click dispatch,







and timeout_ms docstring inspection.







Expected to FAIL (red) until WindowController exists in window/control.py.







"""

from __future__ import annotations


import asyncio


import pytest


from taketurn.errors import (
    InputRejectedError,
    WindowFocusError,
    WindowOwnershipError,
)


from taketurn.models import SessionId


from taketurn.session import ResourceLedger


from taketurn.timing import OperationTiming


from taketurn.window.adapters.base import (
    BoundsPair,
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowAdapterError,
)


from taketurn.window.adapters.fake import FakeWindowAdapter


from taketurn.window.control import WindowController


from taketurn.window.held_input import HeldInputTracker


from taketurn.window.management import WindowManagementService


from taketurn.window.models import (
    Bounds,
    Coordinate,
    CoordinateSpace,
    HoldKind,
    HoldRecord,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)


from taketurn.window.registry import WindowRegistry


from tests.fixtures.manual_clock import ManualClock


_SESSION = "s-1111222233334444aaaabbbbccccdddd"


_HANDLE = "win-1"


_CLIENT = Bounds(x=10, y=20, width=500, height=400, space=CoordinateSpace.CLIENT)


_WINDOW = Bounds(x=10, y=20, width=520, height=460, space=CoordinateSpace.SCREEN)


def _info(handle: str = _HANDLE) -> WindowInfo:
    return WindowInfo(
        handle=handle,
        process_id=1001,
        process_name="proc",
        title="App",
        client_size=Size(width=500, height=400),
        is_visible=True,
        is_minimized=False,
    )


def _monitor() -> MonitorInfo:
    return MonitorInfo(
        monitor_id="m0",
        bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _harness(
    **kwargs: object,
) -> tuple[
    ManualClock,
    FakeWindowAdapter,
    WindowRegistry,
    WindowManagementService,
    HeldInputTracker,
    WindowController,
    SessionId,
]:
    clock = ManualClock(current_ms=1000)

    adapter = FakeWindowAdapter()

    adapter.add_window(_info(), BoundsPair(client=_CLIENT, window=_WINDOW), monitor=_monitor())

    registry = WindowRegistry(adapter)

    session_id = SessionId(_SESSION)

    registry.bind(session_id, WindowSelector(handle=_HANDLE))

    management = WindowManagementService(registry=registry, adapter=adapter, clock=clock)

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    controller = WindowController(
        registry=registry,
        management=management,
        tracker=tracker,
        adapter=adapter,
        clock=clock,
        **kwargs,  # type: ignore[arg-type]
    )

    return clock, adapter, registry, management, tracker, controller, session_id


def _at(x: float, y: float) -> Coordinate:
    return Coordinate(space=CoordinateSpace.CLIENT, x=x, y=y)


@pytest.mark.asyncio
async def test_control_verbs_wait_execute_wait_timing_ut_2_5() -> None:
    # Arrange

    clock, adapter, _, _, _, controller, session_id = _harness()

    timing = OperationTiming(before_ms=50, after_ms=100)

    # Act

    await controller.key_press(session_id, "a", timing=timing, handle=_HANDLE)

    # Assert

    assert clock.sleeps == [50, 100]

    assert clock.events == ["sleep:50", "sleep:100"]

    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]

    assert len(keys) == 1

    assert keys[0].arguments["key"] == "a"

    assert keys[0].arguments["action"] == KeyAction.PRESS


@pytest.mark.asyncio
async def test_type_text_per_char_and_unmappable_key_ut_2_20() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    # Act

    await controller.type_text(session_id, "Hello", handle=_HANDLE)

    # Assert

    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]

    assert [r.arguments["key"] for r in keys] == ["H", "e", "l", "l", "o"]

    # Arrange (refusal)

    adapter.clear_dispatch_log()

    # Act & Assert

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.type_text(session_id, "A\x00B", handle=_HANDLE)

    assert exc_info.value.key_repr == "\\x00"

    assert "unmappable" in exc_info.value.reason.lower()

    assert adapter.dispatch_log() == []


@pytest.mark.asyncio
async def test_hotkey_dangerous_combinations_rejected_ut_2_19() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness(allow_dangerous_hotkeys=False)

    # Act & Assert (refusal)

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.hotkey(session_id, ["Alt", "F4"], handle=_HANDLE)

    assert "dangerous" in exc_info.value.reason.lower()

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []

    # Arrange (permissive harness is fully bound to win-1)

    clock2, adapter2, reg2, mgmt2, trk2, _, session2 = _harness(allow_dangerous_hotkeys=True)

    c2 = WindowController(
        registry=reg2,
        management=mgmt2,
        tracker=trk2,
        adapter=adapter2,
        clock=clock2,
        allow_dangerous_hotkeys=True,
    )

    adapter2.clear_dispatch_log()

    # Act

    await c2.hotkey(session2, ["Alt", "F4"], handle=_HANDLE)

    # Assert

    keys = [r for r in adapter2.dispatch_log() if r.operation == "send_key"]

    actions = [(r.arguments["key"], r.arguments["action"]) for r in keys]

    assert actions == [
        ("Alt", KeyAction.DOWN),
        ("F4", KeyAction.DOWN),
        ("F4", KeyAction.UP),
        ("Alt", KeyAction.UP),
    ]


@pytest.mark.asyncio
async def test_keyboard_verbs_focus_gate_failure_ut_2_1() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    adapter.script_focus_refusal(_HANDLE)

    adapter.clear_dispatch_log()

    # Act & Assert

    with pytest.raises(WindowFocusError):
        await controller.key_press(session_id, "Return", handle=_HANDLE)

    assert [r for r in adapter.dispatch_log() if r.operation == "send_key"] == []


@pytest.mark.asyncio
async def test_pointer_verbs_ungated_focus_ut_2_2() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    adapter.script_focus_refusal(_HANDLE)

    adapter.clear_dispatch_log()

    # Act

    await controller.click(session_id, _at(50, 50), handle=_HANDLE)

    # Assert

    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]

    assert len(ptrs) == 1

    assert ptrs[0].arguments["action"] == PointerAction.CLICK


@pytest.mark.asyncio
async def test_pointer_bounds_refusal_raises_input_rejected_error_ut_2_6() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    # Act & Assert

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.click(session_id, _at(600, 100), handle=_HANDLE)

    assert exc_info.value.bounds == _CLIENT

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []


@pytest.mark.asyncio
async def test_drag_checks_both_endpoints_ut_2_7() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    # Act & Assert

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.drag(session_id, _at(50, 50), _at(700, 50), handle=_HANDLE)

    assert "end" in exc_info.value.reason.lower() or "bound" in exc_info.value.reason.lower()

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []


@pytest.mark.asyncio
async def test_hold_lifecycle_and_max_duration_ut_2_14() -> None:
    # Arrange

    clock, adapter, _, _, tracker, controller, session_id = _harness()

    # Act & Assert (refusal)

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.hold(session_id, HoldKind.KEY, "Shift", duration_ms=40000, handle=_HANDLE)

    assert "max" in exc_info.value.reason.lower()

    assert tracker.held() == frozenset()

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []

    # Act (happy path)

    adapter.clear_dispatch_log()

    await controller.hold(session_id, HoldKind.KEY, "Control", duration_ms=1000, handle=_HANDLE)

    # Assert

    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]

    assert [(r.arguments["key"], r.arguments["action"]) for r in keys] == [
        ("Control", KeyAction.DOWN),
        ("Control", KeyAction.UP),
    ]

    assert 1000 in clock.sleeps

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_hold_release_on_cancellation_ut_2_14() -> None:
    # Arrange

    _, adapter, _, _, tracker, controller, session_id = _harness()

    task = asyncio.ensure_future(
        controller.hold(session_id, HoldKind.KEY, "Shift", duration_ms=5000, handle=_HANDLE)
    )

    await asyncio.sleep(0)

    # Act

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    # Assert

    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]

    assert ("Shift", KeyAction.UP) in [(r.arguments["key"], r.arguments["action"]) for r in keys]

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_wait_clock_only_timing() -> None:
    # Arrange

    clock, adapter, _, _, _, controller, session_id = _harness()

    before = clock.monotonic_ms()

    # Act

    await controller.wait(session_id, 250)

    # Assert

    assert clock.sleeps == [250]

    assert clock.monotonic_ms() == before + 250

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []


@pytest.mark.asyncio
async def test_adapter_error_wrapping_preserves_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    origin = OSError("hardware disconnected")

    def _boom(handle: str, key: str, action: KeyAction) -> None:
        raise origin

    monkeypatch.setattr(adapter, "send_key", _boom)

    # Act & Assert

    with pytest.raises(WindowAdapterError) as exc_info:
        await controller.key_press(session_id, "x", handle=_HANDLE)

    assert exc_info.value.__cause__ is origin


@pytest.mark.asyncio
async def test_ownership_first_refusal_with_zero_dispatches() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    adapter.clear_dispatch_log()

    # Act & Assert

    with pytest.raises(WindowOwnershipError):
        await controller.key_press(session_id, "a", handle="foreign-win")

    assert adapter.dispatch_log() == []


@pytest.mark.asyncio
async def test_double_click_dispatches_double_click_action() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    # Act

    await controller.double_click(session_id, _at(20, 30), handle=_HANDLE)

    # Assert

    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]

    assert len(ptrs) == 1

    assert ptrs[0].arguments["action"] == PointerAction.DOUBLE_CLICK


def test_timeout_ms_docstring_semantics_present() -> None:
    # Arrange

    verbs = [
        "key_press",
        "key_down",
        "key_up",
        "type_text",
        "hotkey",
        "click",
        "double_click",
        "move",
        "pointer_down",
        "pointer_up",
        "drag",
        "scroll",
        "hold",
    ]

    # Act & Assert

    for name in verbs:
        doc = getattr(WindowController, name).__doc__ or ""

        lowered = doc.lower()

        assert "timeout_ms" in lowered, name

        assert "execution" in lowered and "bound" in lowered, name

        assert "fifo" in lowered and "lock" in lowered, name


@pytest.mark.asyncio
async def test_drag_acquires_hold_before_down_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange

    _, adapter, _, _, tracker, controller, session_id = _harness()

    events: list[str] = []

    orig_acquire = tracker.acquire

    orig_send = adapter.send_pointer

    def spy_acquire(*args: object, **kwargs: object) -> HoldRecord:
        events.append("acquire")

        return orig_acquire(*args, **kwargs)  # type: ignore[arg-type]

    def spy_send(handle: str, point: ScreenPoint, action: PointerAction, **kw: object) -> None:
        if action is PointerAction.DOWN:
            events.append("down")

        return orig_send(handle, point, action, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(tracker, "acquire", spy_acquire)

    monkeypatch.setattr(adapter, "send_pointer", spy_send)

    # Act

    await controller.drag(session_id, _at(100.0, 100.0), _at(120.0, 120.0), button="left")

    # Assert

    assert "acquire" in events, "drag must acquire a tracker hold"

    assert "down" in events, "drag must dispatch DOWN"

    assert events.index("acquire") < events.index("down")

    assert tracker.held() == frozenset()

    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]

    assert ptrs[-1].arguments["action"] is PointerAction.UP


@pytest.mark.asyncio
async def test_drag_mid_drag_adapter_failure_releases_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange

    _, adapter, _, _, tracker, controller, session_id = _harness()

    orig_send = adapter.send_pointer

    def boom(handle: str, point: ScreenPoint, action: PointerAction, **kw: object) -> None:
        if action is PointerAction.MOVE:
            raise RuntimeError("adapter failure on MOVE")

        return orig_send(handle, point, action, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(adapter, "send_pointer", boom)

    # Act

    with pytest.raises(Exception):
        await controller.drag(session_id, _at(100.0, 100.0), _at(120.0, 120.0), button="left")

    # Assert

    assert tracker.held() == frozenset(), "mid-drag failure must release the hold"

    ups = [
        r
        for r in adapter.dispatch_log()
        if r.operation == "send_pointer" and r.arguments["action"] is PointerAction.UP
    ]

    assert len(ups) >= 1, "releaser must dispatch matching pointer UP"


@pytest.mark.asyncio
async def test_drag_cancellation_releases_hold_and_propagates() -> None:
    # Arrange

    _, adapter, _, _, tracker, controller, session_id = _harness()

    timing = OperationTiming(before_ms=100)

    task = asyncio.ensure_future(
        controller.drag(session_id, _at(100.0, 100.0), _at(120.0, 120.0), timing=timing)
    )

    await asyncio.sleep(0)

    # Act

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    # Assert

    assert tracker.held() == frozenset(), "cancellation must release the hold"

    ups = [
        r
        for r in adapter.dispatch_log()
        if r.operation == "send_pointer" and r.arguments["action"] is PointerAction.UP
    ]

    assert len(ups) >= 1, "cancellation must release the pointer button cleanly"


def test_hold_record_point_field_additive() -> None:
    # Arrange

    # Act

    legacy = HoldRecord(
        kind=HoldKind.KEY, code="a", handle="w1", ledger_handle="l1", acquired_at_ms=1000
    )

    pointed = HoldRecord(
        kind=HoldKind.POINTER_BUTTON,
        code="left",
        handle="w1",
        ledger_handle="l2",
        acquired_at_ms=1000,
        point=_at(100.0, 100.0),
    )

    # Assert

    assert legacy.point is None

    assert pointed.point == _at(100.0, 100.0)


@pytest.mark.asyncio
async def test_hold_pointer_uses_actual_point_and_records_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange

    _, adapter, _, _, tracker, controller, session_id = _harness()

    seen: list[HoldRecord] = []

    orig_acquire = tracker.acquire

    def spy_acquire(*args: object, **kwargs: object) -> HoldRecord:
        rec = orig_acquire(*args, **kwargs)  # type: ignore[arg-type]

        seen.append(rec)

        return rec

    monkeypatch.setattr(tracker, "acquire", spy_acquire)

    # Act

    await controller.hold(
        session_id, HoldKind.POINTER_BUTTON, "left", duration_ms=100, point=_at(100.0, 100.0)
    )

    # Assert

    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]

    downs = [r for r in ptrs if r.arguments["action"] is PointerAction.DOWN]

    ups = [r for r in ptrs if r.arguments["action"] is PointerAction.UP]

    assert len(downs) == 1 and len(ups) == 1

    assert downs[0].arguments["point"] == ScreenPoint(x=100, y=100)

    assert ups[0].arguments["point"] == ScreenPoint(x=100, y=100)

    assert ScreenPoint(x=0, y=0) not in [r.arguments["point"] for r in ptrs]

    assert len(seen) == 1 and seen[0].point == _at(100.0, 100.0)


@pytest.mark.asyncio
async def test_focus_gate_zero_dispatch_on_failure_ut_2_1() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    adapter.script_focus_refusal(_HANDLE)

    adapter.clear_dispatch_log()

    # Act & Assert

    with pytest.raises(WindowFocusError) as exc_info:
        await controller.key_press(session_id, "a", handle=_HANDLE)

    assert exc_info.value.attempts == 4 + 1

    assert exc_info.value.interval_ms == 100

    assert [r for r in adapter.dispatch_log() if r.operation == "send_key"] == []


@pytest.mark.asyncio
async def test_pointer_ungated_on_focus_failure_ut_2_2() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    adapter.script_focus_refusal(_HANDLE)

    adapter.clear_dispatch_log()

    # Act

    await controller.click(session_id, _at(100.0, 100.0), button="left")

    # Assert

    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]

    assert len(ptrs) == 1

    assert (
        ptrs[0].arguments["action"] is PointerAction.DOWN
        or ptrs[0].arguments["action"] is PointerAction.CLICK
    )


@pytest.mark.asyncio
async def test_pointer_click_out_of_bounds_ut_2_6() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    # Act & Assert

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.click(session_id, _at(600.0, 600.0))

    assert exc_info.value.bounds == _CLIENT

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []


@pytest.mark.asyncio
async def test_drag_bounds_check_both_endpoints_ut_2_7() -> None:
    # Arrange

    _, adapter, _, _, _, controller, session_id = _harness()

    # Act & Assert

    with pytest.raises(InputRejectedError):
        await controller.drag(session_id, _at(100.0, 100.0), _at(600.0, 600.0))

    # Assert

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []


@pytest.mark.asyncio
async def test_hold_duration_timing_and_max_duration_ut_2_14() -> None:
    # Arrange

    clock, adapter, _, _, tracker, controller, session_id = _harness()

    # Act & Assert (refusal before dispatch)

    with pytest.raises(InputRejectedError):
        await controller.hold(session_id, HoldKind.KEY, "shift", duration_ms=40000)

    assert [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")] == []

    # Act (happy path advances clock)

    adapter.clear_dispatch_log()

    before = clock.monotonic_ms()

    await controller.hold(session_id, HoldKind.KEY, "shift", duration_ms=100)

    # Assert

    assert clock.monotonic_ms() == before + 100

    assert 100 in clock.sleeps

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_cross_session_hold_isolation_ut_2_17() -> None:
    # Arrange

    from taketurn.models import SessionId as _Sid

    from taketurn.session import ResourceLedger as _Ledger

    from taketurn.window.held_input import HeldInputTracker as _Tracker

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    other_id = _Sid("s-99998888777766665555444433332222")

    registry.bind(other_id, WindowSelector(handle=_HANDLE))

    other_tracker = _Tracker(ledger=_Ledger())

    other_management = WindowManagementService(registry=registry, adapter=adapter, clock=clock)

    other_controller = WindowController(
        registry=registry,
        management=other_management,
        tracker=other_tracker,
        adapter=adapter,
        clock=clock,
    )

    await controller.hold(session_id, HoldKind.KEY, "a", duration_ms=50)

    await other_controller.hold(other_id, HoldKind.KEY, "b", duration_ms=50)

    # Assert

    assert tracker.held() == frozenset()

    assert other_tracker.held() == frozenset()

    assert controller is not other_controller


@pytest.mark.asyncio
async def test_post_failure_session_reusable_ut_2_18() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    # Act: fail first with out-of-bounds end, then succeed.

    with pytest.raises(InputRejectedError):
        await controller.drag(session_id, _at(20, 30), _at(900, 900))

    await controller.click(session_id, _at(20, 30))

    # Assert

    assert tracker.held() == frozenset()

    ops = [r.operation for r in adapter.dispatch_log()]

    assert "send_pointer" in ops


@pytest.mark.asyncio
async def test_hold_key_point_none_pointer_point_populated() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    seen: list[object] = []

    orig_acquire = tracker.acquire

    def _spy(
        kind: HoldKind,
        code: str,
        handle: str,
        releaser: object,
        point: object = None,
    ) -> HoldRecord:
        seen.append(point)

        return orig_acquire(kind, code, handle, releaser, point=point)  # type: ignore[arg-type]

    tracker.acquire = _spy  # type: ignore[method-assign]

    try:
        # Act

        await controller.hold(session_id, HoldKind.KEY, "shift", duration_ms=10)

        await controller.hold(
            session_id, HoldKind.POINTER_BUTTON, "left", duration_ms=10, point=_at(20, 30)
        )

    finally:
        tracker.acquire = orig_acquire  # type: ignore[method-assign]

    # Assert

    assert seen[0] is None

    assert seen[1] is not None


@pytest.mark.asyncio
async def test_hold_pointer_out_of_bounds_refused_zero_dispatch() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    # Act

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.hold(
            session_id,
            HoldKind.POINTER_BUTTON,
            "left",
            duration_ms=50,
            point=_at(900, 900),
        )

    # Assert

    assert "outside safe client bounds" in exc_info.value.reason

    sends = [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")]

    assert sends == []

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_hold_key_ignores_bounds_check() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    # Act: key hold carries no point so no bounds check applies.

    await controller.hold(session_id, HoldKind.KEY, "shift", duration_ms=10)

    # Assert

    assert tracker.held() == frozenset()

    assert 10 in clock.sleeps


@pytest.mark.asyncio
async def test_drag_end_out_of_bounds_refused_zero_dispatch() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    adapter.clear_dispatch_log()

    # Act

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.drag(session_id, _at(20, 30), _at(900, 900))

    # Assert

    assert "outside safe client bounds" in exc_info.value.reason

    sends = [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")]

    assert sends == []

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_drag_mid_failure_releases_hold_tolerating_up() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    calls = {"n": 0}

    orig_pointer = adapter.send_pointer

    def _boom(
        handle: str,
        point: ScreenPoint,
        action: PointerAction,
        button: str | None = None,
        **kwargs: object,
    ) -> None:
        calls["n"] += 1

        if calls["n"] == 2:
            raise RuntimeError("mid-drag OS failure")

        orig_pointer(handle, point, action, button, **kwargs)  # type: ignore[arg-type]

    adapter.send_pointer = _boom  # type: ignore[method-assign]

    try:
        # Act

        with pytest.raises(WindowAdapterError):
            await controller.drag(session_id, _at(20, 30), _at(60, 70))

    finally:
        adapter.send_pointer = orig_pointer  # type: ignore[method-assign]

    # Assert: hold released; UP dispatched at least once (down + cleanup UP tolerated).

    assert tracker.held() == frozenset()

    ups = [
        r
        for r in adapter.dispatch_log()
        if r.operation == "send_pointer" and r.arguments.get("action") == PointerAction.UP
    ]

    assert len(ups) >= 1


@pytest.mark.asyncio
async def test_hold_cancellation_releases_hold_ut_2_10() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    task = asyncio.ensure_future(
        controller.hold(session_id, HoldKind.KEY, "shift", duration_ms=5000)
    )

    await asyncio.sleep(0)

    # Act

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    # Assert

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_scroll_out_of_bounds_refused_with_fields() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    adapter.clear_dispatch_log()

    # Act

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.scroll(session_id, _at(900, 900), delta=3)

    # Assert

    assert "outside safe client bounds" in exc_info.value.reason

    sends = [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")]
    assert sends == []


@pytest.mark.asyncio
async def test_move_out_of_bounds_refused_with_fields() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    adapter.clear_dispatch_log()

    # Act

    with pytest.raises(InputRejectedError) as exc_info:
        await controller.move(session_id, _at(900, 900))

    # Assert

    assert "outside safe client bounds" in exc_info.value.reason

    sends = [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")]

    assert sends == []


@pytest.mark.asyncio
async def test_wait_negative_ms_refused() -> None:
    # Arrange

    clock, adapter, registry, management, tracker, controller, session_id = _harness()

    # Act

    with pytest.raises(ValueError, match="non-negative"):
        await controller.wait(session_id, -5)

    # Assert

    assert clock.sleeps == []


@pytest.mark.asyncio
async def test_gap_key_down_dispatches_down_action() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.key_down(session_id, "a", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [(r.arguments["key"], r.arguments["action"]) for r in keys] == [("a", KeyAction.DOWN)]


@pytest.mark.asyncio
async def test_gap_key_up_dispatches_up_action() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.key_up(session_id, "a", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [(r.arguments["key"], r.arguments["action"]) for r in keys] == [("a", KeyAction.UP)]


@pytest.mark.asyncio
async def test_gap_type_text_skips_newline_tab_cr() -> None:
    # Phase 3 discard behavior superseded by Phase 4 AC-6 honesty: newline/CR map
    # to ENTER and TAB maps to TAB instead of being skipped.
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.type_text(session_id, "a\nb	c\rd", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [r.arguments["key"] for r in keys] == ["a", "ENTER", "b", "TAB", "c", "ENTER", "d"]


@pytest.mark.asyncio
async def test_gap_hotkey_safe_combo_dispatches_down_up() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.hotkey(session_id, ["ctrl", "c"], handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    actions = [(r.arguments["key"], r.arguments["action"]) for r in keys]
    assert actions == [
        ("ctrl", KeyAction.DOWN),
        ("c", KeyAction.DOWN),
        ("c", KeyAction.UP),
        ("ctrl", KeyAction.UP),
    ]


@pytest.mark.asyncio
async def test_gap_move_happy_path_dispatches_move() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.move(session_id, _at(20, 30), handle=_HANDLE)
    # Assert
    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]
    assert len(ptrs) == 1
    assert ptrs[0].arguments["action"] == PointerAction.MOVE
    assert ptrs[0].arguments["point"] == ScreenPoint(x=20, y=30)


@pytest.mark.asyncio
async def test_gap_pointer_down_happy_path() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.pointer_down(session_id, _at(20, 30), handle=_HANDLE)
    # Assert
    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]
    assert len(ptrs) == 1
    assert ptrs[0].arguments["action"] == PointerAction.DOWN


@pytest.mark.asyncio
async def test_gap_pointer_up_happy_path() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.pointer_up(session_id, _at(20, 30), handle=_HANDLE)
    # Assert
    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]
    assert len(ptrs) == 1
    assert ptrs[0].arguments["action"] == PointerAction.UP


@pytest.mark.asyncio
async def test_gap_scroll_happy_path_with_delta() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.scroll(session_id, _at(20, 30), delta=3, handle=_HANDLE)
    # Assert
    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]
    assert len(ptrs) == 1
    assert ptrs[0].arguments["action"] == PointerAction.SCROLL
    assert ptrs[0].arguments["scroll_delta"] == 3


@pytest.mark.asyncio
async def test_gap_scroll_default_delta_zero() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.scroll(session_id, _at(20, 30), handle=_HANDLE)
    # Assert
    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]
    assert len(ptrs) == 1
    assert ptrs[0].arguments["scroll_delta"] == 0


@pytest.mark.asyncio
async def test_gap_check_bounds_non_client_space_refused() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    coord = Coordinate(space=CoordinateSpace.SCREEN, x=20, y=30)
    # Act & Assert
    with pytest.raises(InputRejectedError) as exc_info:
        await controller.click(session_id, coord, handle=_HANDLE)
    # Assert
    assert "CLIENT" in exc_info.value.reason
    assert exc_info.value.bounds == _CLIENT
    sends = [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")]
    assert sends == []


@pytest.mark.asyncio
async def test_gap_dispatch_adapter_taketurn_error_passthrough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    origin = InputRejectedError(key_repr="k", reason="boom")

    def _boom(handle: str, key: str, action: KeyAction) -> None:
        raise origin

    monkeypatch.setattr(adapter, "send_key", _boom)
    # Act & Assert
    with pytest.raises(InputRejectedError) as exc_info:
        await controller.key_press(session_id, "x", handle=_HANDLE)
    # Assert
    assert exc_info.value is origin


@pytest.mark.asyncio
async def test_gap_hold_zero_duration_raises_value_error() -> None:
    # Arrange
    clock, adapter, _, _, tracker, controller, session_id = _harness()
    # Act & Assert
    with pytest.raises(ValueError, match="positive"):
        await controller.hold(session_id, HoldKind.KEY, "shift", duration_ms=0)
    # Assert
    assert tracker.held() == frozenset()
    sends = [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")]
    assert sends == []
    assert clock.sleeps == []


@pytest.mark.asyncio
async def test_gap_hold_pointer_no_point_uses_placeholder() -> None:
    # Arrange
    _, adapter, _, _, tracker, controller, session_id = _harness()
    # Act
    await controller.hold(session_id, HoldKind.POINTER_BUTTON, "left", duration_ms=10)
    # Assert
    ptrs = [r for r in adapter.dispatch_log() if r.operation == "send_pointer"]
    downs = [r for r in ptrs if r.arguments["action"] is PointerAction.DOWN]
    ups = [r for r in ptrs if r.arguments["action"] is PointerAction.UP]
    assert len(downs) == 1 and len(ups) >= 1
    assert downs[0].arguments["point"] == ScreenPoint(x=0, y=0)
    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_type_text_newline_dispatches_enter_ut_3_1() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.type_text(session_id, "hello\nworld", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [r.arguments["key"] for r in keys] == [
        "h",
        "e",
        "l",
        "l",
        "o",
        "ENTER",
        "w",
        "o",
        "r",
        "l",
        "d",
    ]
    assert all(r.arguments["action"] == KeyAction.PRESS for r in keys)


@pytest.mark.asyncio
async def test_type_text_crlf_single_enter_ut_3_2() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.type_text(session_id, "a\r\nb", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [r.arguments["key"] for r in keys] == ["a", "ENTER", "b"]


@pytest.mark.asyncio
async def test_type_text_lone_cr_single_enter_ut_3_3() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.type_text(session_id, "a\rb", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [r.arguments["key"] for r in keys] == ["a", "ENTER", "b"]


@pytest.mark.asyncio
async def test_type_text_tab_dispatches_tab_ut_3_4() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.type_text(session_id, "a\tb", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [r.arguments["key"] for r in keys] == ["a", "TAB", "b"]


@pytest.mark.asyncio
async def test_type_text_mixed_separators_in_order_ut_3_5() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    # Act
    await controller.type_text(session_id, "a\nb\rc\td", handle=_HANDLE)
    # Assert
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [r.arguments["key"] for r in keys] == ["a", "ENTER", "b", "ENTER", "c", "TAB", "d"]


@pytest.mark.asyncio
async def test_type_text_other_nonprintable_rejected_tt013_zero_dispatch_ut_3_6() -> None:
    # Arrange (clear setup touches from registry.bind so the zero-dispatch assert is exact)
    _, adapter, _, _, _, controller, session_id = _harness()
    adapter.clear_dispatch_log()
    # Act & Assert
    with pytest.raises(InputRejectedError) as exc_info:
        await controller.type_text(session_id, "A\x07B", handle=_HANDLE)
    assert exc_info.value.code == "TT-013"
    assert adapter.dispatch_log() == []


@pytest.mark.asyncio
async def test_type_text_exhaustive_control_chars_ut_3_7() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    allowed = {"\n": "ENTER", "\r": "ENTER", "\t": "TAB"}
    # Act & Assert
    for code in list(range(0x00, 0x20)) + [0x7F]:
        char = chr(code)
        adapter.clear_dispatch_log()
        if char in allowed:
            await controller.type_text(session_id, f"a{char}b", handle=_HANDLE)
            keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
            assert [r.arguments["key"] for r in keys] == ["a", allowed[char], "b"]
        else:
            with pytest.raises(InputRejectedError):
                await controller.type_text(session_id, f"a{char}b", handle=_HANDLE)
            assert adapter.dispatch_log() == []


@pytest.mark.asyncio
async def test_type_text_wait_execute_wait_ut_3_8() -> None:
    # Arrange
    clock, adapter, _, _, _, controller, session_id = _harness()
    timing = OperationTiming(before_ms=10, after_ms=20)
    # Act
    await controller.type_text(session_id, "a\nb", timing=timing, handle=_HANDLE)
    # Assert
    assert clock.sleeps == [10, 20]
    keys = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert [r.arguments["key"] for r in keys] == ["a", "ENTER", "b"]


@pytest.mark.asyncio
async def test_type_text_focus_gate_unchanged_ut_3_9() -> None:
    # Arrange (refusal must target _HANDLE per script_focus_refusal(handle) contract)
    _, adapter, _, _, _, controller, session_id = _harness()
    adapter.script_focus_refusal(_HANDLE)
    # Act & Assert
    with pytest.raises(WindowFocusError):
        await controller.type_text(session_id, "a\nb", handle=_HANDLE)
    assert [r for r in adapter.dispatch_log() if r.operation == "send_key"] == []


@pytest.mark.asyncio
async def test_hotkey_releases_held_keys_in_finally_when_step_raises() -> None:
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    original_send_key = adapter.send_key

    def failing_send_key(handle: str, key: str, action: KeyAction) -> None:
        if key == "a" and action == KeyAction.DOWN:
            raise RuntimeError("injected send_key failure on third key")
        original_send_key(handle=handle, key=key, action=action)

    adapter.send_key = failing_send_key  # type: ignore[method-assign]
    # Act
    with pytest.raises(WindowAdapterError):
        await controller.hotkey(session_id, ["ctrl", "shift", "a"], handle=_HANDLE)
    # Assert
    key_events = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    down_keys = [r.arguments["key"] for r in key_events if r.arguments["action"] == KeyAction.DOWN]
    up_keys = [r.arguments["key"] for r in key_events if r.arguments["action"] == KeyAction.UP]
    assert down_keys == ["ctrl", "shift"]
    assert up_keys == ["shift", "ctrl"]


@pytest.mark.asyncio
async def test_hotkey_releases_pressed_keys_when_body_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WindowController.hotkey must release already-pressed keys if a subsequent key DOWN raises."""
    # Arrange
    _, adapter, _, _, _, controller, session_id = _harness()
    recorded: list[tuple[str, KeyAction]] = []

    def _failing_send_key(handle: str, key: str, action: KeyAction) -> None:
        recorded.append((key, action))
        if key == "c" and action is KeyAction.DOWN:
            raise OSError("injected send_key failure on second key")

    monkeypatch.setattr(adapter, "send_key", _failing_send_key)

    # Act & Assert
    with pytest.raises(WindowAdapterError):
        await controller.hotkey(session_id, ["ctrl", "c"], handle=_HANDLE)

    assert ("ctrl", KeyAction.DOWN) in recorded
    assert (
        "ctrl",
        KeyAction.UP,
    ) in recorded, "hotkey must release already-pressed keys via KeyAction.UP in a finally block"


def test_window_facade_does_not_expose_unowned_controller(tmp_path: object) -> None:
    """TakeTurn.window must not expose a session-unowned WindowController property."""
    # Arrange
    from pathlib import Path

    from taketurn import TakeTurn

    tt = TakeTurn(storage_root=str(Path(str(tmp_path)) / "store"))
    try:
        # Act & Assert
        assert not hasattr(tt.window, "controller")
    finally:
        tt.shutdown()
