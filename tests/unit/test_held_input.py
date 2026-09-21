"""Red-phase unit tests for HeldInputTracker (Phase 3 Sprint 2 Task 3).



Covers UT-2.8, UT-2.9, UT-2.11, UT-2.12, UT-2.13, ledger-released guard,

TT-013 validation, CancelledError propagation, held() type, unknown release.

Expected to FAIL (red) until HeldInputTracker exists in window/held_input.py.

"""

from __future__ import annotations


import asyncio

from collections.abc import Awaitable, Callable


import pytest


from taketurn.errors import InputRejectedError

from taketurn.models import ResourceKind

from taketurn.session import ResourceLedger

from taketurn.window.held_input import HeldInputTracker

from taketurn.window.models import HoldKind, HoldRecord


def _recorder(log: list[str], label: str) -> Callable[[], Awaitable[None]]:
    async def _release() -> None:
        log.append(label)

    return _release


@pytest.mark.asyncio
async def test_acquire_registration_strictly_precedes_dispatch_order() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    event_log: list[str] = []

    orig_register = ledger.register

    def wrapped_register(
        kind: ResourceKind, handle: str, releaser: Callable[[], Awaitable[None]]
    ) -> None:
        event_log.append("ledger_registered")

        orig_register(kind, handle, releaser)

    ledger.register = wrapped_register  # type: ignore[method-assign]

    async def fake_release() -> None:
        event_log.append("releaser_called")

    # Act

    rec = tracker.acquire(HoldKind.KEY, "KeyA", "w1", fake_release)

    event_log.append("adapter_dispatch_down")

    # Assert

    assert event_log[:2] == ["ledger_registered", "adapter_dispatch_down"]

    assert rec in tracker.held()


@pytest.mark.asyncio
async def test_mid_hold_exception_leaves_held_empty_with_matching_release() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    released: list[str] = []

    async def rel() -> None:
        released.append("KeyA")

    # Act

    tracker.acquire(HoldKind.KEY, "KeyA", "w1", rel)

    try:
        raise RuntimeError("mid-hold failure")

    except RuntimeError:
        await ledger.release_all()

    # Assert

    assert tracker.held() == frozenset()

    assert released == ["KeyA"]


@pytest.mark.asyncio
async def test_close_two_holds_leaves_held_empty_and_releases_in_reverse_order() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    order: list[str] = []

    async def rel1() -> None:
        order.append("first")

    async def rel2() -> None:
        order.append("second")

    tracker.acquire(HoldKind.KEY, "KeyA", "w1", rel1)

    tracker.acquire(HoldKind.POINTER_BUTTON, "Left", "w1", rel2)

    # Act

    await ledger.release_all()

    # Assert

    assert tracker.held() == frozenset()

    assert order == ["second", "first"]


@pytest.mark.asyncio
async def test_failing_releaser_captured_as_cleanup_warning_and_remainder_released() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    executed: list[str] = []

    async def fail_rel() -> None:
        raise RuntimeError("Device disconnected")

    async def succ_rel() -> None:
        executed.append("survivor")

    tracker.acquire(HoldKind.KEY, "KeyA", "w1", succ_rel)

    rec2 = tracker.acquire(HoldKind.KEY, "KeyB", "w1", fail_rel)

    # Act

    warnings = await tracker.release_all()

    # Assert

    assert len(warnings) == 1

    assert warnings[0].kind == ResourceKind.INPUT_HOLD

    assert warnings[0].handle == rec2.ledger_handle

    assert "Device disconnected" in warnings[0].message

    assert executed == ["survivor"]

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_release_idempotent_no_second_dispatch() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    calls: list[int] = []

    async def rel() -> None:
        calls.append(1)

    rec = tracker.acquire(HoldKind.KEY, "KeyA", "w1", rel)

    # Act

    await tracker.release(rec)

    await tracker.release(rec)

    # Assert

    assert calls == [1]

    assert rec not in tracker.held()


@pytest.mark.asyncio
async def test_acquire_on_released_ledger_or_tracker_raises_runtime_error() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    await ledger.release_all()

    async def dummy() -> None:
        pass

    # Act & Assert

    with pytest.raises(RuntimeError):
        tracker.acquire(HoldKind.KEY, "KeyA", "w1", dummy)


@pytest.mark.asyncio
async def test_acquire_invalid_arguments_raises_input_rejected_error() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def dummy() -> None:
        pass

    # Act & Assert

    with pytest.raises(InputRejectedError) as exc_info1:
        tracker.acquire(HoldKind.KEY, "", "w1", dummy)

    with pytest.raises(InputRejectedError) as exc_info2:
        tracker.acquire(HoldKind.KEY, "KeyA", "", dummy)

    assert exc_info1.value.code == "TT-013"

    assert exc_info2.value.code == "TT-013"

    assert tracker.held() == frozenset()

    assert ledger.resource_count == 0


@pytest.mark.asyncio
async def test_release_all_cancelled_error_propagates() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def cancelling_rel() -> None:
        raise asyncio.CancelledError()

    tracker.acquire(HoldKind.KEY, "KeyA", "w1", cancelling_rel)

    # Act & Assert

    with pytest.raises(asyncio.CancelledError):
        await tracker.release_all()


@pytest.mark.asyncio
async def test_held_returns_immutable_frozenset() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def dummy() -> None:
        pass

    rec = tracker.acquire(HoldKind.KEY, "KeyA", "w1", dummy)

    # Act

    result = tracker.held()

    # Assert

    assert isinstance(result, frozenset)

    assert rec in result


@pytest.mark.asyncio
async def test_release_unknown_record_is_silent_noop() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    untracked = HoldRecord(
        kind=HoldKind.KEY,
        code="X",
        handle="w99",
        ledger_handle="input_hold_999",
        acquired_at_ms=100,
    )

    # Act

    await tracker.release(untracked)

    # Assert

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_acquire_releaser_not_callable_raises_value_error() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    # Act / Assert

    with pytest.raises(ValueError, match="releaser must be a callable"):
        tracker.acquire(
            HoldKind.KEY,
            "a",
            "w1",
            "not-callable",  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_acquire_empty_code_refusal_carries_diagnostic_fields() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def _rel() -> None:
        return None

    # Act

    with pytest.raises(InputRejectedError) as exc_info:
        tracker.acquire(HoldKind.KEY, "", "w1", _rel)

    # Assert

    assert exc_info.value.reason == "Hold code must be a non-empty string"

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_acquire_empty_handle_refusal_carries_diagnostic_fields() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def _rel() -> None:
        return None

    # Act

    with pytest.raises(InputRejectedError) as exc_info:
        tracker.acquire(HoldKind.KEY, "a", "", _rel)

    # Assert

    assert exc_info.value.reason == "Window handle must be a non-empty string"

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_acquire_none_ledger_raises_value_error() -> None:
    # Arrange / Act / Assert

    with pytest.raises(ValueError, match="ledger must be an instance"):
        HeldInputTracker(ledger=None)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_acquire_after_release_all_raises_runtime_error() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def _rel() -> None:
        return None

    await tracker.release_all()

    # Act / Assert

    with pytest.raises(RuntimeError, match="released HeldInputTracker"):
        tracker.acquire(HoldKind.KEY, "a", "w1", _rel)


@pytest.mark.asyncio
async def test_release_all_twice_second_returns_empty() -> None:
    # Arrange

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def _rel() -> None:
        return None

    tracker.acquire(HoldKind.KEY, "a", "w1", _rel)

    # Act

    first = await tracker.release_all()

    second = await tracker.release_all()

    # Assert

    assert first == []

    assert second == []

    assert tracker.held() == frozenset()


@pytest.mark.asyncio
async def test_cancel_scope_mid_hold_cleanup_leaves_held_empty_ut_2_10() -> None:
    # Arrange

    from taketurn.concurrency import ConcurrencyCoordinator

    from taketurn.models import SessionId

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    coordinator = ConcurrencyCoordinator()

    session_id = SessionId("s-1111222233334444aaaabbbbccccdddd")

    released: list[str] = []

    async def _rel() -> None:
        released.append("up")

    record = tracker.acquire(HoldKind.KEY, "shift", "w1", _rel)

    assert record in tracker.held()

    async def _blocked_op() -> None:
        await asyncio.sleep(60)

    # Act: run op inside cancel scope, cancel mid-hold, then cleanup holds.

    async def _scoped() -> None:
        async with coordinator.cancel_scope(session_id):
            await _blocked_op()

    task = asyncio.ensure_future(_scoped())

    await asyncio.sleep(0)

    coordinator.cancel(session_id)

    await asyncio.gather(task, return_exceptions=True)

    await tracker.release(record)

    # Assert

    assert tracker.held() == frozenset()

    assert released == ["up"]


@pytest.mark.asyncio
async def test_acquire_key_hold_point_is_none_pointer_hold_point_populated() -> None:
    # Arrange

    from taketurn.window.models import Coordinate, CoordinateSpace

    ledger = ResourceLedger()

    tracker = HeldInputTracker(ledger=ledger)

    async def _rel() -> None:
        return None

    # Act

    key_rec = tracker.acquire(HoldKind.KEY, "shift", "w1", _rel)

    pt = Coordinate(space=CoordinateSpace.CLIENT, x=10.0, y=20.0)

    ptr_rec = tracker.acquire(HoldKind.POINTER_BUTTON, "left", "w1", _rel, point=pt)
    # Assert

    assert key_rec.point is None

    assert ptr_rec.point == pt

    assert len(tracker.held()) == 2
