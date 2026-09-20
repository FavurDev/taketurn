"""TDD red-phase suite for ConcurrencyCoordinator (Phase 2 Sprint 3 Task 4).

Covers blueprint TEST 1-8. Headless, deterministic, AAA-structured.
Red phase: taketurn.concurrency does not exist yet, so these tests fail.
"""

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
