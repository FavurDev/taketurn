"""Red-phase unit tests for WindowManagementService (Phase 3 Sprint 2 Task 2).

Covers UT-2.3, UT-2.4, foreign-handle ownership refusals, minimized and
dead-window renderability refusals, plus happy-path and edge cases.
Expected to FAIL (red) until WindowManagementService exists.
"""

from __future__ import annotations

import dataclasses

import pytest

from taketurn.errors import (
    ObservationError,
    WindowFocusError,
    WindowNotFoundError,
    WindowOwnershipError,
)
from taketurn.models import SessionId
from taketurn.window.adapters.base import BoundsPair, WindowAdapterError
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.management import FocusResult, WindowManagementService
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)
from taketurn.window.registry import WindowRegistry
from tests.fixtures.manual_clock import ManualClock


def _info(handle: str, title: str, pid: int, minimized: bool = False) -> WindowInfo:
    return WindowInfo(
        handle=handle,
        process_id=pid,
        process_name="proc",
        title=title,
        client_size=Size(width=100, height=100),
        is_visible=True,
        is_minimized=minimized,
    )


def _bounds_pair() -> BoundsPair:
    client = Bounds(x=0, y=0, width=100, height=100, space=CoordinateSpace.CLIENT)
    window = Bounds(x=0, y=0, width=120, height=130, space=CoordinateSpace.SCREEN)
    return BoundsPair(client=client, window=window)


def _monitor() -> MonitorInfo:
    return MonitorInfo(
        monitor_id="m0",
        bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _script(adapter: FakeWindowAdapter, handle: str, title: str, pid: int) -> None:
    adapter.add_window(_info(handle, title, pid), _bounds_pair(), monitor=_monitor())


class _GrantOnSecondAdapter(FakeWindowAdapter):
    """Refuse the first focus_once call, grant the second, recording dispatches."""

    def __init__(self) -> None:
        super().__init__()
        self._calls = 0

    def focus_once(self, handle: str) -> bool:
        self._calls += 1
        super().focus_once(handle)
        return self._calls >= 2


@pytest.mark.asyncio
async def test_ensure_focus_five_attempts_failure_ut_2_3() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_1", "App", 1001)
    adapter.script_focus_refusal("win_1")
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_1"))
    clock = ManualClock()
    service = WindowManagementService(registry=registry, adapter=adapter, clock=clock)
    # Act
    with pytest.raises(WindowFocusError) as exc_info:
        await service.ensure_focus(session_id=session_id)
    # Assert
    assert exc_info.value.attempts == 5
    assert exc_info.value.interval_ms == 100
    assert exc_info.value.handle == "win_1"
    assert clock.sleeps == [100, 100, 100, 100]
    focus_ops = [r for r in adapter.dispatch_log() if r.operation == "focus_once"]
    assert len(focus_ops) == 5
    assert all(r.handle == "win_1" for r in focus_ops)


@pytest.mark.asyncio
async def test_ensure_focus_second_attempt_success_ut_2_4() -> None:
    # Arrange
    adapter = _GrantOnSecondAdapter()
    adapter.add_window(_info("win_1", "App", 1001), _bounds_pair(), monitor=_monitor())
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_1"))
    clock = ManualClock()
    service = WindowManagementService(registry=registry, adapter=adapter, clock=clock)
    # Act
    result = await service.ensure_focus(session_id=session_id)
    # Assert
    assert isinstance(result, FocusResult) is True
    assert result.acquired is True
    assert result.attempts == 2
    assert clock.sleeps == [100]
    focus_ops = [r for r in adapter.dispatch_log() if r.operation == "focus_once"]
    assert len(focus_ops) == 2


@pytest.mark.asyncio
async def test_ensure_focus_first_attempt_success() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_1", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_1"))
    clock = ManualClock()
    service = WindowManagementService(registry=registry, adapter=adapter, clock=clock)
    # Act
    result = await service.ensure_focus(session_id=session_id)
    # Assert
    assert result.acquired is True
    assert result.attempts == 1
    assert clock.sleeps == []
    focus_ops = [r for r in adapter.dispatch_log() if r.operation == "focus_once"]
    assert len(focus_ops) == 1


@pytest.mark.asyncio
async def test_bounds_foreign_handle_raises_window_ownership_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_owned", "Owned", 1001)
    _script(adapter, "win_foreign", "Foreign", 1002)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_owned"))
    adapter.clear_dispatch_log()
    service = WindowManagementService(registry=registry, adapter=adapter)
    # Act
    with pytest.raises(WindowOwnershipError) as exc_info:
        await service.bounds(session_id=session_id, handle="win_foreign")
    # Assert
    assert exc_info.value.requested_handle == "win_foreign"
    assert exc_info.value.owned_handle == "win_owned"
    assert adapter.dispatch_log() == []


@pytest.mark.asyncio
async def test_bounds_success_returns_bounds_pair() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_1", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_1"))
    service = WindowManagementService(registry=registry, adapter=adapter)
    # Act
    bounds_pair = await service.bounds(session_id=session_id)
    # Assert
    assert isinstance(bounds_pair, BoundsPair) is True
    assert bounds_pair.client.space is CoordinateSpace.CLIENT
    assert bounds_pair.window.space is CoordinateSpace.SCREEN
    bounds_ops = [r for r in adapter.dispatch_log() if r.operation == "get_bounds"]
    assert len(bounds_ops) >= 1
    assert bounds_ops[-1].handle == "win_1"


@pytest.mark.asyncio
async def test_bounds_adapter_error_wrapped_preserves_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_1", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_1"))
    origin = RuntimeError("OS API failure")

    def _boom(handle: str) -> BoundsPair:
        raise origin

    monkeypatch.setattr(adapter, "get_bounds", _boom)
    service = WindowManagementService(registry=registry, adapter=adapter)
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        await service.bounds(session_id=session_id)
    # Assert
    assert isinstance(exc_info.value, WindowAdapterError) is True
    assert isinstance(exc_info.value, RuntimeError) is True
    assert exc_info.value.origin is origin


@pytest.mark.asyncio
async def test_assert_renderable_minimized_window_raises_observation_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    adapter.add_window(
        _info("win_min", "App", 1001, minimized=True), _bounds_pair(), monitor=_monitor()
    )
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_min"))
    service = WindowManagementService(registry=registry, adapter=adapter)
    # Act
    with pytest.raises(ObservationError) as exc_info:
        await service.assert_renderable(session_id=session_id)
    # Assert
    text = str(exc_info.value).lower()
    assert "minimized" in text or "unrenderable" in text


@pytest.mark.asyncio
async def test_assert_renderable_unalive_window_raises_observation_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_dead", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_dead"))
    adapter.remove_window("win_dead")
    service = WindowManagementService(registry=registry, adapter=adapter)
    # Act
    with pytest.raises((WindowNotFoundError, ObservationError)) as exc_info:
        await service.assert_renderable(session_id=session_id)
    # Assert
    assert (
        "win_dead" in str(exc_info.value).lower()
        or "vanish" in str(exc_info.value).lower()
        or "alive" in str(exc_info.value).lower()
        or "unrenderable" in str(exc_info.value).lower()
    )


@pytest.mark.asyncio
async def test_assert_renderable_success_returns_none() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_ok", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_ok"))
    service = WindowManagementService(registry=registry, adapter=adapter)
    # Act
    result = await service.assert_renderable(session_id=session_id)
    # Assert
    assert result is None
    ops = [r.operation for r in adapter.dispatch_log()]
    assert "is_alive" in ops
    assert "is_renderable" in ops


@pytest.mark.asyncio
async def test_ensure_focus_foreign_handle_raises_window_ownership_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_owned", "Owned", 1001)
    _script(adapter, "win_foreign", "Foreign", 1002)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_owned"))
    clock = ManualClock()
    service = WindowManagementService(registry=registry, adapter=adapter, clock=clock)
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowOwnershipError):
        await service.ensure_focus(session_id=session_id, handle="win_foreign")
    # Assert
    assert clock.sleeps == []
    assert adapter.dispatch_log() == []


@pytest.mark.asyncio
async def test_assert_renderable_foreign_handle_raises_window_ownership_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "win_owned", "Owned", 1001)
    _script(adapter, "win_foreign", "Foreign", 1002)
    registry = WindowRegistry(adapter)
    session_id = SessionId("sess_1")
    registry.bind(session_id, WindowSelector(handle="win_owned"))
    service = WindowManagementService(registry=registry, adapter=adapter)
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowOwnershipError):
        await service.assert_renderable(session_id=session_id, handle="win_foreign")
    # Assert
    assert adapter.dispatch_log() == []


def test_focus_result_dataclass_validation() -> None:
    # Arrange
    # Act
    valid_first = FocusResult(acquired=True, attempts=1)
    valid_last = FocusResult(acquired=False, attempts=5)
    # Assert
    assert valid_first.acquired is True
    assert valid_first.attempts == 1
    assert valid_last.acquired is False
    assert valid_last.attempts == 5
    with pytest.raises(dataclasses.FrozenInstanceError):
        valid_first.acquired = False
    with pytest.raises(ValueError):
        FocusResult(acquired="yes", attempts=1)  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        FocusResult(acquired=True, attempts=0)
    with pytest.raises(ValueError):
        FocusResult(acquired=True, attempts=True)  # type: ignore[call-arg]


@pytest.mark.asyncio
async def test_focus_adapter_error_wrapped_preserves_cause() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "w1", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("s-1111222233334444aaaabbbbccccdddd")
    registry.bind(session_id, WindowSelector(handle="w1"))
    clock = ManualClock()
    mgmt = WindowManagementService(registry=registry, adapter=adapter, clock=clock)

    def _boom(handle: str) -> bool:
        raise RuntimeError("OS focus failed")

    adapter.focus_once = _boom  # type: ignore[method-assign]
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        await mgmt.ensure_focus(session_id, "w1")
    # Assert
    assert isinstance(exc_info.value.__cause__, RuntimeError)


@pytest.mark.asyncio
async def test_renderable_adapter_error_wrapped_preserves_cause() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "w1", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("s-1111222233334444aaaabbbbccccdddd")
    registry.bind(session_id, WindowSelector(handle="w1"))
    clock = ManualClock()
    mgmt = WindowManagementService(registry=registry, adapter=adapter, clock=clock)

    def _boom(handle: str) -> bool:
        raise RuntimeError("OS alive check failed")

    adapter.is_alive = _boom  # type: ignore[method-assign]
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        await mgmt.assert_renderable(session_id, "w1")
    # Assert
    assert isinstance(exc_info.value.__cause__, RuntimeError)


@pytest.mark.asyncio
async def test_bounds_taketurn_error_passthrough_not_wrapped() -> None:
    # Arrange
    from taketurn.errors import WindowNotFoundError

    adapter = FakeWindowAdapter()
    _script(adapter, "w1", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("s-1111222233334444aaaabbbbccccdddd")
    registry.bind(session_id, WindowSelector(handle="w1"))
    clock = ManualClock()
    mgmt = WindowManagementService(registry=registry, adapter=adapter, clock=clock)

    def _vanished(handle: str) -> BoundsPair:
        raise WindowNotFoundError(handle=handle)

    adapter.get_bounds = _vanished  # type: ignore[method-assign]
    # Act / Assert
    with pytest.raises(WindowNotFoundError) as exc_info:
        await mgmt.bounds(session_id, "w1")
    assert exc_info.value.handle == "w1"
    assert exc_info.value.handle == "w1"


@pytest.mark.asyncio
async def test_management_default_clock_constructs() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "w1", "App", 1001)
    registry = WindowRegistry(adapter)
    # Act
    mgmt = WindowManagementService(registry=registry, adapter=adapter)
    # Assert
    assert mgmt is not None


@pytest.mark.asyncio
async def test_ensure_focus_taketurn_error_passthrough() -> None:
    # Arrange
    from taketurn.errors import WindowFocusError

    adapter = FakeWindowAdapter()
    _script(adapter, "w1", "App", 1001)
    registry = WindowRegistry(adapter)
    session_id = SessionId("s-1111222233334444aaaabbbbccccdddd")
    registry.bind(session_id, WindowSelector(handle="w1"))
    clock = ManualClock()
    mgmt = WindowManagementService(registry=registry, adapter=adapter, clock=clock)

    def _refuse(handle: str) -> bool:
        raise WindowFocusError(attempts=1, interval_ms=100, handle=handle)

    adapter.focus_once = _refuse  # type: ignore[method-assign]
    # Act / Assert
    with pytest.raises(WindowFocusError) as exc_info:
        await mgmt.ensure_focus(session_id, "w1")
    assert exc_info.value.handle == "w1"
    assert exc_info.value.attempts == 1
