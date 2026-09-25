"""Unit tests for the SequenceExecutor interaction lock (TT-120).

Headless: real ConcurrencyCoordinator plus FakeTarget doubles only, no GUI.
Real-timing queue-wait tests use small limits (50-200 ms) with a +100 ms
tolerance per Sprint 2 risk mitigation R1.

Green phase: the executor acquires the interaction lock through
ConcurrencyCoordinator.target_lock under asyncio.timeout (TT-120), so all
eight tests below pass. No test constructs asyncio.Lock/Queue/Semaphore.

DEVIATION (session surface): SessionRegistry birth paths always validate a
non-empty target_key, so the instrument-only case (TEST 2) builds a
SessionRecord directly with target_key="" instead of going through the
registry. The executor contract under test is _derive_lock_key(record).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.config import RuntimeConfig
from taketurn.errors import (
    InstrumentTimeoutError,
    QueueWaitTimeoutError,
    SequenceError,
    SequenceStepError,
)
from taketurn.models import SessionId, SessionRecord, SessionStatus
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import Interaction, SequenceLimits
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock
from tests.fixtures.fake_target import FakeTarget

_HOLDER_HOLD_S = 0.30
_WAITER_LIMIT_MS = 80
_TOLERANCE_MS = 100


def _make_registry(tmp_path: Path) -> tuple[SessionRegistry, FakeTarget, SessionId]:
    """Build a registry with one attached FakeTarget session."""
    # Arrange helper shared by all tests.
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    target = FakeTarget()
    sid = registry.attach(target)
    return registry, target, sid


def _executor(registry: SessionRegistry) -> SequenceExecutor:
    """Build an executor wired to the registry's real coordinator."""
    # Arrange helper shared by all tests.
    coordinator = registry._coordinator
    assert isinstance(coordinator, ConcurrencyCoordinator)
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=SystemClock(),
        runtime=registry._runtime,
        instrument=None,
    )


def _waiter_interaction(sid: SessionId, limit_ms: int = _WAITER_LIMIT_MS) -> Interaction:
    """Build a single-op interaction bounded by a small queue-wait limit."""
    # Arrange helper shared by the TT-120 contention tests.
    builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=limit_ms))
    builder.window.key("a")
    return builder.run()


async def _hold_lock(
    coordinator: ConcurrencyCoordinator, key: str, hold_s: float = _HOLDER_HOLD_S
) -> None:
    """Hold the interaction lock for hold_s seconds (contending holder)."""
    async with coordinator.target_lock(key):
        await asyncio.sleep(hold_s)


async def _run_waiter_behind_holder(
    executor: SequenceExecutor,
    coordinator: ConcurrencyCoordinator,
    lock_key: str,
    interaction: Interaction,
) -> QueueWaitTimeoutError:
    """Run the waiter while the holder owns the lock; return the TT-120."""
    # Act helper: holder acquires first, waiter must time out behind it.
    holder = asyncio.create_task(_hold_lock(coordinator, lock_key))
    await asyncio.sleep(0.02)
    try:
        with pytest.raises(QueueWaitTimeoutError) as excinfo:
            await executor.run_async(interaction)
    finally:
        await holder
    return excinfo.value


def _instrument_only_record() -> SessionRecord:
    """Build a session record with no window target (instrument-only)."""
    # Arrange helper for TEST 2; direct construction is required because the
    # registry birth path rejects empty target keys (see module docstring).
    return SessionRecord(
        session_id=SessionId("ses_testinstrumentonly000000000000000001"),
        status=SessionStatus.ACTIVE,
        origin="attached",
        target_key="",
        created_at=datetime.now(timezone.utc),
    )


class TestLockKeyDerivation:
    """TEST 1..2: interaction lock key derivation."""

    def test_window_target_key_derivation(self, tmp_path: Path) -> None:
        """Derive interaction:<target_key> for a window-target session."""
        # Arrange: registry, target, and executor wired to the real coordinator.
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        record = registry.get(sid)
        try:
            # Act: derive the lock key for the session record.
            derive = getattr(executor, "_derive_lock_key")
            key = derive(record)
            # Assert: namespaced key tracks the session target.
            assert key == f"interaction:{target.target_key()}"
        finally:
            registry._runtime.shutdown()

    def test_instrument_only_key_derivation(self, tmp_path: Path) -> None:
        """Derive the instrument fallback key when no window target exists."""
        # Arrange: executor plus a target-less session record.
        registry, _target, _sid = _make_registry(tmp_path)
        executor = _executor(registry)
        record = _instrument_only_record()
        try:
            # Act: derive the lock key for the instrument-only record.
            derive = getattr(executor, "_derive_lock_key")
            key = derive(record)
            # Assert: stable fallback key for instrument-only sessions.
            assert key == f"interaction:session:{record.session_id}"
        finally:
            registry._runtime.shutdown()


class TestQueueWaitTimeout:
    """TEST 3..7: TT-120 queue-wait expiry behind a long holder."""

    def test_queue_wait_expiry_behind_holder(self, tmp_path: Path) -> None:
        """Waiter behind a long holder raises TT-120 within limit..limit+100ms."""
        # Arrange: holder owns interaction:<target_key>; waiter limit 80 ms.
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        lock_key = f"interaction:{target.target_key()}"
        interaction = _waiter_interaction(sid)
        try:
            # Act: run the waiter while the holder owns the lock.
            error = asyncio.run(
                _run_waiter_behind_holder(executor, registry._coordinator, lock_key, interaction)
            )
            # Assert: waited_ms within [limit, limit+100] and nothing dispatched.
            assert error.limit_ms == _WAITER_LIMIT_MS
            assert _WAITER_LIMIT_MS <= error.waited_ms <= _WAITER_LIMIT_MS + _TOLERANCE_MS
            assert error.target_key == lock_key
            assert target.call_log == []
        finally:
            registry._runtime.shutdown()

    def test_queue_wait_error_identity(self, tmp_path: Path) -> None:
        """TT-120 is a QueueWaitTimeoutError/SequenceError, never TT-137."""
        # Arrange: contended lock with a bounded waiter.
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        lock_key = f"interaction:{target.target_key()}"
        interaction = _waiter_interaction(sid)
        try:
            # Act: capture the queue-wait error.
            error = asyncio.run(
                _run_waiter_behind_holder(executor, registry._coordinator, lock_key, interaction)
            )
            # Assert: exact taxonomy identity.
            assert error.code == "TT-120"
            assert isinstance(error, QueueWaitTimeoutError)
            assert isinstance(error, SequenceError)
            assert not isinstance(error, InstrumentTimeoutError)
        finally:
            registry._runtime.shutdown()

    def test_holder_completes_unaffected(self, tmp_path: Path) -> None:
        """Holder acquires the interaction lock and runs to completed."""
        # Arrange: holder interaction plus a spy recording lock acquisition.
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        lock_key = f"interaction:{target.target_key()}"
        acquired: list[str] = []
        coordinator = registry._coordinator
        original_target_lock = coordinator.target_lock

        def _spy(key: str):  # type: ignore[no-untyped-def]
            acquired.append(key)
            return original_target_lock(key)

        coordinator.target_lock = _spy  # type: ignore[method-assign]
        builder = InteractionBuilder(session_id=sid)
        builder.window.key("a")
        interaction = builder.run()
        try:
            # Act: run the holder to completion.
            result = asyncio.run(executor.run_async(interaction))
            # Assert: lock acquired for the interaction key, run unaffected.
            assert lock_key in acquired
            assert result.status == "completed"
            assert [entry[0] for entry in target.call_log] == ["key_press"]
        finally:
            coordinator.target_lock = original_target_lock  # type: ignore[method-assign]
            registry._runtime.shutdown()

    def test_partial_result_projection(self, tmp_path: Path) -> None:
        """TT-120 carries a failed SequenceResult with all steps not_executed."""
        # Arrange: two-op waiter so projection covers every step.
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        lock_key = f"interaction:{target.target_key()}"
        builder = InteractionBuilder(
            session_id=sid, limits=SequenceLimits(max_runtime_ms=_WAITER_LIMIT_MS)
        )
        builder.window.key("a")
        builder.window.key("b")
        interaction = builder.run()
        try:
            # Act: capture the TT-120 partial result.
            error = asyncio.run(
                _run_waiter_behind_holder(executor, registry._coordinator, lock_key, interaction)
            )
            # Assert: failed projection, nothing executed, nothing started.
            result = error.result
            assert result is not None
            assert result.status == "failed"
            assert len(result.steps) == len(interaction.operations)
            assert all(step.status == "not_executed" for step in result.steps)
            assert all(step.started_ms is None for step in result.steps)
        finally:
            registry._runtime.shutdown()

    def test_holder_session_id_never_disclosed(self, tmp_path: Path) -> None:
        """TT-120 diagnostics never disclose the holder session id."""
        # Arrange: distinct holder session sharing the target lock key.
        registry, target, waiter_sid = _make_registry(tmp_path)
        holder_target = FakeTarget(target_key=target.target_key())
        holder_sid = registry.attach(holder_target)
        executor = _executor(registry)
        lock_key = f"interaction:{target.target_key()}"
        interaction = _waiter_interaction(waiter_sid)
        try:
            # Act: waiter times out behind the other session's holder.
            error = asyncio.run(
                _run_waiter_behind_holder(executor, registry._coordinator, lock_key, interaction)
            )
            # Assert: holder identity appears nowhere in the error surface.
            surface = str(error) + repr(error) + repr(vars(error))
            assert str(holder_sid) not in surface
        finally:
            registry._runtime.shutdown()


class TestLockEnclosesCleanup:
    """TEST 8: the lock context encloses compensator cleanup."""

    def test_lock_encloses_compensator_cleanup(self, tmp_path: Path) -> None:
        """Failing op under the lock releases the hold before lock release."""
        # Arrange: key_down registers compensation; instrument op fails (no service).
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        lock_key = f"interaction:{target.target_key()}"
        acquired: list[str] = []
        released: list[str] = []
        coordinator = registry._coordinator
        original_target_lock = coordinator.target_lock

        def _spy(key: str):  # type: ignore[no-untyped-def]
            acquired.append(key)
            cm = original_target_lock(key)

            class _Wrapper:
                async def __aenter__(self) -> None:
                    await cm.__aenter__()

                async def __aexit__(self, *args: object) -> bool | None:
                    result = await cm.__aexit__(*args)
                    released.append(key)
                    return result

            return _Wrapper()

        coordinator.target_lock = _spy  # type: ignore[method-assign]
        builder = InteractionBuilder(session_id=sid)
        builder.window.key_down("shift")
        builder.instrument.call("tool_x")
        interaction = builder.run()
        try:
            # Act: run fails on the instrument op; compensator releases the hold.
            with pytest.raises(SequenceStepError):
                asyncio.run(executor.run_async(interaction))
            # Assert: compensating key_up dispatched under the lock, lock released.
            ops = [entry[0] for entry in target.call_log]
            assert "key_down" in ops
            assert "key_up" in ops
            assert ops.index("key_up") > ops.index("key_down")
            assert lock_key in acquired
            assert lock_key in released
            # Assert: lock is free again — a follow-up run acquires it cleanly.
            follow = _waiter_interaction(sid, limit_ms=5000)
            result = asyncio.run(executor.run_async(follow))
            assert result.status == "completed"
        finally:
            coordinator.target_lock = original_target_lock  # type: ignore[method-assign]
            registry._runtime.shutdown()
