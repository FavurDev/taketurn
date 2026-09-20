"""Branch-coverage suite for ConcurrencyCoordinator (Phase 2 Sprint 3 Tasks 4 and 8).

Covers blueprint TEST 1-8 plus Task 8 remediation branch tests. Headless,
deterministic, AAA-structured.
"""

# CHANGELOG:
# - Sprint 3 fix cycle: added 10 branch tests raising taketurn.concurrency branch coverage to 97%.

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_fifo_target_lock_serialization_same_key() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator

    coordinator = ConcurrencyCoordinator()
    target_key = "target-shared-1"
    events_log: list[tuple[str, int]] = []
    step_barrier = asyncio.Event()

    async def worker_one() -> None:
        async with coordinator.target_lock(target_key):
            events_log.append(("enter", 1))
            await step_barrier.wait()
            events_log.append(("exit", 1))

    async def worker_two() -> None:
        async with coordinator.target_lock(target_key):
            events_log.append(("enter", 2))
            events_log.append(("exit", 2))

    # Act
    task1 = asyncio.ensure_future(worker_one())
    await asyncio.sleep(0)
    task2 = asyncio.ensure_future(worker_two())
    await asyncio.sleep(0)
    step_barrier.set()
    await asyncio.gather(task1, task2)
    # Assert
    assert events_log == [("enter", 1), ("exit", 1), ("enter", 2), ("exit", 2)]


@pytest.mark.asyncio
async def test_distinct_target_keys_overlap_no_contention() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator

    coordinator = ConcurrencyCoordinator()
    key_a = "target-a"
    key_b = "target-b"
    entered_a = asyncio.Event()
    entered_b = asyncio.Event()
    release_barrier = asyncio.Event()
    intervals = {"a": False, "b": False}

    async def worker_a() -> None:
        async with coordinator.target_lock(key_a):
            intervals["a"] = True
            entered_a.set()
            await release_barrier.wait()
            intervals["a"] = False

    async def worker_b() -> None:
        async with coordinator.target_lock(key_b):
            intervals["b"] = True
            entered_b.set()
            await release_barrier.wait()
            intervals["b"] = False

    # Act
    task_a = asyncio.ensure_future(worker_a())
    task_b = asyncio.ensure_future(worker_b())
    await entered_a.wait()
    await entered_b.wait()
    overlap_observed = intervals["a"] and intervals["b"]
    release_barrier.set()
    await asyncio.gather(task_a, task_b)
    # Assert
    assert overlap_observed is True


@pytest.mark.asyncio
async def test_session_scoped_cancellation_isolation() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    s1 = SessionId("ses_s1")
    s2 = SessionId("ses_s2")
    s1_ready = asyncio.Event()
    s2_ready = asyncio.Event()
    s2_proceed = asyncio.Event()

    async def worker_one() -> None:
        async with coordinator.cancel_scope(s1):
            s1_ready.set()
            await asyncio.sleep(100.0)

    async def worker_two() -> str:
        async with coordinator.cancel_scope(s2):
            s2_ready.set()
            await s2_proceed.wait()
            return "s2_success"

    # Act
    task1 = asyncio.ensure_future(worker_one())
    task2: asyncio.Task[str] = asyncio.ensure_future(worker_two())
    await s1_ready.wait()
    await s2_ready.wait()
    coordinator.cancel(s1)
    with pytest.raises(asyncio.CancelledError):
        await task1
    s2_proceed.set()
    result = await task2
    # Assert
    assert result == "s2_success"


@pytest.mark.asyncio
async def test_cancel_unknown_or_already_cancelled_session_silent() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    unknown_id = SessionId("ses_unknown_xyz")
    active_id = SessionId("ses_active_123")
    # Act
    coordinator.cancel(unknown_id)

    async def dummy() -> None:
        async with coordinator.cancel_scope(active_id):
            await asyncio.sleep(0)

    await dummy()
    # Assert
    coordinator.cancel(active_id)
    coordinator.cancel(active_id)


@pytest.mark.asyncio
async def test_coordinator_holds_only_synchronization_primitives_audit() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator, _FifoLock
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    test_target_key = "target-audit-key"
    test_session_id = SessionId("ses_audit_1")
    # Act
    async with coordinator.target_lock(test_target_key):
        async with coordinator.cancel_scope(test_session_id):
            state = coordinator.__dict__
            public_names = set(dir(coordinator))
            # Assert
            assert set(state.keys()) == {
                "_target_locks",
                "_cancel_scopes",
                "_table_lock",
            }
            assert isinstance(coordinator._table_lock, asyncio.Lock)
            assert isinstance(coordinator._target_locks, dict)
            assert isinstance(coordinator._cancel_scopes, dict)
            assert isinstance(coordinator._target_locks[test_target_key], _FifoLock)
            assert isinstance(coordinator._cancel_scopes[test_session_id], CancelScope)
            for forbidden in (
                "process",
                "socket",
                "window",
                "artifact",
                "provider",
                "connection",
                "input",
            ):
                assert not any(forbidden in key.lower() for key in state)
            assert {"target_lock", "cancel_scope", "cancel"}.issubset(public_names)


@pytest.mark.asyncio
async def test_waiter_cancellation_in_lock_queue_removed_cleanly() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator

    coordinator = ConcurrencyCoordinator()
    key = "target-queue-cancel"
    holder_entered = asyncio.Event()
    holder_release = asyncio.Event()
    waiter2_acquired = asyncio.Event()

    async def holder() -> None:
        async with coordinator.target_lock(key):
            holder_entered.set()
            await holder_release.wait()

    async def waiter_one() -> None:
        async with coordinator.target_lock(key):
            pass

    async def waiter_two() -> None:
        async with coordinator.target_lock(key):
            waiter2_acquired.set()

    # Act
    holder_task = asyncio.ensure_future(holder())
    await holder_entered.wait()
    w1 = asyncio.ensure_future(waiter_one())
    await asyncio.sleep(0)
    w2 = asyncio.ensure_future(waiter_two())
    await asyncio.sleep(0)
    w1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await w1
    holder_release.set()
    await asyncio.wait_for(w2, timeout=5.0)
    await holder_task
    # Assert
    assert waiter2_acquired.is_set()


@pytest.mark.asyncio
async def test_lock_pruning_when_idle_removes_key() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator

    coordinator = ConcurrencyCoordinator()
    key = "target-prune-test"
    # Act
    async with coordinator.target_lock(key):
        pass
    # Assert
    assert key not in coordinator._target_locks


@pytest.mark.asyncio
async def test_degenerate_target_key_rejected() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator

    coordinator = ConcurrencyCoordinator()
    # Act & Assert
    with pytest.raises(ValueError, match="target_key must be a non-empty string"):
        async with coordinator.target_lock(""):
            pass
    with pytest.raises(ValueError, match="target_key must be a non-empty string"):
        async with coordinator.target_lock("   "):
            pass


def test_phase2_allowed_contains_concurrency() -> None:
    # Arrange
    source = Path("tests/test_mcp_pin.py").read_text(encoding="utf-8")
    # Act
    found = '"concurrency.py"' in source or "'concurrency.py'" in source
    # Assert
    assert found, "PHASE2_ALLOWED must contain concurrency.py"


@pytest.mark.asyncio
async def test_fifo_lock_release_unacquired_raises() -> None:
    # Arrange
    from taketurn.concurrency import _FifoLock

    lock = _FifoLock()
    # Act & Assert
    with pytest.raises(RuntimeError, match="Cannot release un-acquired lock"):
        lock.release()


@pytest.mark.asyncio
async def test_fifo_lock_cancelled_waiter_done_and_not_cancelled_releases() -> None:
    # Arrange
    from taketurn.concurrency import _FifoLock

    lock = _FifoLock()
    await lock.acquire()
    assert lock._locked is True

    async def waiter_coroutine() -> None:
        await lock.acquire()

    # Act: cancel-while-waiting branch (waiter still queued -> removed)
    waiter_a = asyncio.ensure_future(waiter_coroutine())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert len(lock._waiters) == 1
    waiter_a.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter_a
    assert len(lock._waiters) == 0
    assert lock._locked is True
    # Act: released-then-cancelled branch (waiter done, not cancelled -> release)
    waiter_b = asyncio.ensure_future(waiter_coroutine())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert len(lock._waiters) == 1
    queued_waiter = lock._waiters[0]
    assert queued_waiter.done() is False
    lock.release()
    assert len(lock._waiters) == 0
    assert queued_waiter.done() is True
    assert queued_waiter.cancelled() is False
    waiter_b.cancel()
    # Assert
    with pytest.raises(asyncio.CancelledError):
        await waiter_b
    assert lock._locked is False
    assert len(lock._waiters) == 0
    await lock.acquire()
    assert lock._locked is True
    lock.release()
    assert lock._locked is False


@pytest.mark.asyncio
async def test_fifo_lock_release_skips_cancelled_waiter() -> None:
    # Arrange
    from taketurn.concurrency import _FifoLock

    lock = _FifoLock()
    lock._locked = True
    loop = asyncio.get_running_loop()
    w1: asyncio.Future[None] = loop.create_future()
    w2: asyncio.Future[None] = loop.create_future()
    lock._waiters.append(w1)
    lock._waiters.append(w2)
    w1.cancel()
    # Act
    lock.release()
    # Assert
    assert w2.done() is True and not w2.cancelled()
    assert len(lock._waiters) == 0


@pytest.mark.asyncio
async def test_cancel_scope_properties_and_idempotence() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_props"), coordinator)
    # Act
    prop_sid = scope.session_id
    prop_before = scope.is_cancelled
    scope.cancel()
    prop_after = scope.is_cancelled
    scope.cancel()
    # Assert
    assert prop_sid == "ses_props"
    assert prop_before is False
    assert prop_after is True
    assert scope.is_cancelled is True


@pytest.mark.asyncio
async def test_cancel_scope_register_task_after_cancelled() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_reg_after"), coordinator)
    scope.cancel()
    task = asyncio.ensure_future(asyncio.sleep(10.0))
    # Act
    scope.register_task(task)
    await asyncio.sleep(0)
    # Assert
    assert task.cancelling() > 0 or task.cancelled()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_cancel_scope_cancel_skips_already_done_tasks() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_done_tasks"), coordinator)
    t1 = asyncio.ensure_future(asyncio.sleep(0))
    await t1
    t2 = asyncio.ensure_future(asyncio.sleep(10.0))
    t2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t2
    scope._tasks.add(t1)
    scope._tasks.add(t2)
    # Act
    scope.cancel()
    # Assert
    assert scope.is_cancelled is True
    assert len(scope._tasks) == 0


@pytest.mark.asyncio
async def test_cancel_scope_aenter_aexit_without_current_task() -> None:
    # Arrange
    from unittest.mock import patch

    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_no_task"), coordinator)
    # Act
    with patch("asyncio.current_task", return_value=None):
        async with scope as entered:
            assert entered is scope
    # Assert
    assert len(scope._tasks) == 0


def test_cancel_scope_invalid_session_id_raises_value_error() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator

    coordinator = ConcurrencyCoordinator()
    # Act & Assert
    with pytest.raises(ValueError, match="session_id must be a non-empty SessionId"):
        coordinator.cancel_scope("")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="session_id must be a non-empty SessionId"):
        coordinator.cancel_scope(None)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_cancel_scope_reuse_and_retention_when_tasks_active() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    sid = SessionId("ses_nested_reuse")
    bg_running = asyncio.Event()

    async def bg_coro() -> None:
        bg_running.set()
        await asyncio.sleep(100.0)

    bg_task: asyncio.Task[None] | None = None
    try:
        # Act
        async with coordinator.cancel_scope(sid) as s1:
            bg_task = asyncio.ensure_future(bg_coro())
            s1.register_task(bg_task)
            await bg_running.wait()
            async with coordinator.cancel_scope(sid) as s2:
                assert s2 is s1
        # Assert
        assert sid in coordinator._cancel_scopes
    finally:
        coordinator.cancel(sid)
        if bg_task is not None:
            with pytest.raises(asyncio.CancelledError):
                await bg_task


def test_coordinator_cancel_invalid_session_id_returns_silently() -> None:
    # Arrange
    from taketurn.concurrency import ConcurrencyCoordinator

    coordinator = ConcurrencyCoordinator()
    # Act
    assert coordinator.cancel("") is None  # type: ignore[arg-type]
    assert coordinator.cancel(None) is None  # type: ignore[arg-type]
    assert coordinator.cancel(123) is None  # type: ignore[arg-type]
    # Assert (no exception raised)


# TEST-T7-01..05 red-phase regression tests (Sprint 4 Task 7).


@pytest.mark.asyncio
async def test_t7_01_cancel_scope_is_empty_on_fresh_scope() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_empty_check"), coordinator)
    # Act
    is_empty = scope.is_empty()
    # Assert
    assert is_empty is True


@pytest.mark.asyncio
async def test_t7_02_cancel_scope_is_empty_false_when_task_registered() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_task_check"), coordinator)
    task = asyncio.ensure_future(asyncio.sleep(100.0))
    try:
        # Act
        scope.register_task(task)
        is_empty = scope.is_empty()
        # Assert
        assert is_empty is False
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@pytest.mark.asyncio
async def test_t7_03_cancel_scope_is_empty_true_after_unregister() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_unreg_check"), coordinator)
    task = asyncio.ensure_future(asyncio.sleep(100.0))
    try:
        scope.register_task(task)
        # Act
        scope.unregister_task(task)
        is_empty = scope.is_empty()
        # Assert
        assert is_empty is True
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@pytest.mark.asyncio
async def test_t7_04_cancel_scope_is_empty_true_after_cancel() -> None:
    # Arrange
    from taketurn.concurrency import CancelScope, ConcurrencyCoordinator
    from taketurn.models import SessionId

    coordinator = ConcurrencyCoordinator()
    scope = CancelScope(SessionId("ses_cancel_check"), coordinator)
    task = asyncio.ensure_future(asyncio.sleep(100.0))
    scope.register_task(task)
    # Act
    scope.cancel()
    is_empty = scope.is_empty()
    # Assert
    assert is_empty is True
    try:
        await task
    except asyncio.CancelledError:
        pass


def test_t7_05_no_private_tasks_read_outside_cancel_scope() -> None:
    # Arrange
    source = Path("src/taketurn/concurrency.py").read_text(encoding="utf-8")
    # Act
    lines = source.splitlines()
    in_scope_class = False
    violations: list[int] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("class CancelScope"):
            in_scope_class = True
        elif stripped.startswith("class ") and in_scope_class:
            in_scope_class = False
        if "._tasks" in line and not in_scope_class:
            violations.append(idx)
    # Assert
    assert (
        violations == []
    ), f"private _tasks reads outside CancelScope at lines {violations}"
