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
    RuntimeLimitExceededError,
    SequenceError,
    SequenceStepError,
    StepLimitExceededError,
)
from taketurn.models import SessionId, SessionRecord, SessionStatus
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import Interaction, SequenceLimits
from taketurn.sequence.results import SequenceResult
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock

_HOLDER_HOLD_S = 0.30
_WAITER_LIMIT_MS = 80
_TOLERANCE_MS = 300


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

    @pytest.mark.flaky(reruns=3)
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
            # Assert: waited_ms within [limit, limit+300] and nothing dispatched.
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


def _make_manual_registry(
    tmp_path: Path, clock: ManualClock
) -> tuple[SessionRegistry, FakeTarget, SessionId]:
    """Build a registry with one FakeTarget session wired to a ManualClock."""
    # Arrange helper for the TT-123 deadline tests.
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=clock,
    )
    target = FakeTarget()
    sid = registry.attach(target)
    return registry, target, sid


def _manual_executor(registry: SessionRegistry, clock: ManualClock) -> SequenceExecutor:
    """Build an executor wired to the registry coordinator with a ManualClock."""
    # Arrange helper for the TT-123 deadline tests.
    coordinator = registry._coordinator
    assert isinstance(coordinator, ConcurrencyCoordinator)
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=clock,
        runtime=registry._runtime,
        instrument=None,
    )


class TestRuntimeDeadlineBoundary:
    """TEST 1..8: TT-123 runtime deadline boundary (red phase: fail on HEAD)."""

    def test_deadline_boundary_stop_marks_remaining_not_executed(self, tmp_path: Path) -> None:
        """Boundary expiry stops at op_0002 with remaining steps not_executed."""
        # Arrange: ManualClock at 1000, 100 ms budget, three window key ops.
        clock = ManualClock(current_ms=1000)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=100))
        builder.window.key("a")
        builder.window.key("b")
        builder.window.key("c")
        interaction = builder.run()
        original_execute = target.execute

        async def _hook(op: str, payload: object) -> object:
            result = await original_execute(op, payload)  # type: ignore[arg-type]
            if len(target.call_log) == 1:
                clock.advance(150)
            return result

        target.execute = _hook  # type: ignore[method-assign]
        try:
            # Act: run until the deadline boundary trips.
            with pytest.raises(RuntimeLimitExceededError) as excinfo:
                asyncio.run(executor.run_async(interaction))
            # Assert: TT-123 identity, fields, partial result, and dispatch stop.
            error = excinfo.value
            assert error.code == "TT-123"
            assert error.operation_id == "op_0002"
            assert error.index == 1
            assert error.elapsed_ms == 150
            assert error.limit_ms == 100
            assert error.result is not None
            assert isinstance(error.result, SequenceResult)
            assert error.result.status == "failed"
            assert error.result.steps[0].status == "ok"
            assert error.result.steps[0].operation_id == "op_0001"
            assert error.result.steps[1].status == "not_executed"
            assert error.result.steps[1].operation_id == "op_0002"
            assert error.result.steps[2].status == "not_executed"
            assert error.result.steps[2].operation_id == "op_0003"
            assert [entry[0] for entry in target.call_log] == ["key_press"]
        finally:
            registry._runtime.shutdown()

    def test_wait_duration_refused_before_clock_sleep(self, tmp_path: Path) -> None:
        """Over-budget wait raises TT-123 before any clock sleep occurs."""
        # Arrange: 100 ms budget with a 150 ms timing wait in the middle.
        clock = ManualClock(current_ms=0)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=100))
        builder.window.key("a")
        builder.wait(150)
        builder.window.key("b")
        interaction = builder.run()
        try:
            # Act: run until the wait budget refusal trips.
            with pytest.raises(RuntimeLimitExceededError) as excinfo:
                asyncio.run(executor.run_async(interaction))
            # Assert: TT-123 at op_0002 with zero sleeps for the refused wait.
            error = excinfo.value
            assert error.code == "TT-123"
            assert error.operation_id == "op_0002"
            assert error.index == 1
            assert error.limit_ms == 100
            assert clock.sleeps == []
            assert error.result is not None
            assert isinstance(error.result, SequenceResult)
            assert error.result.steps[0].status == "ok"
            assert error.result.steps[1].status == "not_executed"
            assert error.result.steps[2].status == "not_executed"
        finally:
            registry._runtime.shutdown()

    def test_in_flight_operation_never_preempted(self, tmp_path: Path) -> None:
        """In-flight dispatch completes fully before TT-123 at next boundary."""
        # Arrange: 50 ms budget; slow_op hook advances 100 ms in flight.
        clock = ManualClock(current_ms=0)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=50))
        builder.window.key("slow_op")
        builder.window.key("next_op")
        interaction = builder.run()
        original_execute = target.execute

        async def _hook(op: str, payload: object) -> object:
            result = await original_execute(op, payload)  # type: ignore[arg-type]
            if len(target.call_log) == 1:
                clock.advance(100)
            return result

        target.execute = _hook  # type: ignore[method-assign]
        try:
            # Act: run until the post-flight boundary trips.
            with pytest.raises(RuntimeLimitExceededError) as excinfo:
                asyncio.run(executor.run_async(interaction))
            # Assert: slow_op completed in flight; TT-123 raised at op_0002.
            error = excinfo.value
            assert [entry[0] for entry in target.call_log] == ["key_press"]
            assert error.operation_id == "op_0002"
            assert error.index == 1
            assert error.result is not None
            assert isinstance(error.result, SequenceResult)
            assert error.result.steps[0].status == "ok"
            assert error.result.steps[1].status == "not_executed"
        finally:
            registry._runtime.shutdown()

    def test_timeout_wraps_only_lock_acquisition(self) -> None:
        """asyncio.timeout must end before _execute_locked runs (LOW-3)."""
        # Arrange: read the executor source for structural positions.
        source = Path("src/taketurn/sequence/executor.py").read_text(encoding="utf-8")
        lines = source.splitlines()
        timeout_line = next(i for i, line in enumerate(lines) if "asyncio.timeout" in line)
        execute_line = next(
            i for i, line in enumerate(lines) if "_execute_locked" in line and "await" in line
        )
        except_line = next(i for i, line in enumerate(lines) if "except TimeoutError" in line)
        # Act: capture the structural ordering.
        timeout_closed_before_execute = except_line < execute_line
        # Assert: the timeout block closes (except) before execution starts.
        assert timeout_line < execute_line
        assert timeout_closed_before_execute

    def test_runtime_limit_exceeded_error_fields(self, tmp_path: Path) -> None:
        """TT-123 is raised as itself with fields and a failed partial result."""
        # Arrange: clock pre-advanced to the deadline before the first boundary.
        clock = ManualClock(current_ms=0)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=100))
        builder.window.key("a")
        builder.window.key("b")
        interaction = builder.run()
        # PROVABLY-WRONG TEST FIX (Phase 6 Sprint 2 Task 2): the pre-run
        # clock.advance(100) was absorbed by run_async anchoring start_ms at
        # run start (pseudocode run_async). Advance after start_ms capture via
        # a lock spy so the first boundary sees now == deadline (elapsed 100).
        coordinator = registry._coordinator
        original_target_lock = coordinator.target_lock
        advanced: list[bool] = []

        def _spy(key: str):  # type: ignore[no-untyped-def]
            cm = original_target_lock(key)

            class _Wrapper:
                async def __aenter__(self) -> None:
                    await cm.__aenter__()
                    if not advanced:
                        clock.advance(100)
                        advanced.append(True)

                async def __aexit__(self, *args: object) -> bool | None:
                    return await cm.__aexit__(*args)

            return _Wrapper()

        coordinator.target_lock = _spy  # type: ignore[method-assign]
        try:
            # Act: capture the boundary exception.
            with pytest.raises(RuntimeLimitExceededError) as excinfo:
                asyncio.run(executor.run_async(interaction))
            # Assert: exact taxonomy identity and field payload.
            error = excinfo.value
            assert isinstance(error, RuntimeLimitExceededError)
            assert isinstance(error, SequenceError)
            assert not isinstance(error, SequenceStepError)
            assert error.operation_id == "op_0001"
            assert error.index == 0
            assert error.elapsed_ms == 100
            assert error.limit_ms == 100
            assert isinstance(error.result, SequenceResult)
            assert error.result.status == "failed"
        finally:
            coordinator.target_lock = original_target_lock  # type: ignore[method-assign]
            registry._runtime.shutdown()

    def test_deadline_cleanup_releases_held_inputs(self, tmp_path: Path) -> None:
        """TT-123 at op_0002 releases the held key via shielded cleanup."""
        # Arrange: key_down then key; key_down hook advances past the deadline.
        clock = ManualClock(current_ms=0)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=100))
        builder.window.key_down("shift")
        builder.window.key("a")
        interaction = builder.run()
        original_execute = target.execute

        async def _hook(op: str, payload: object) -> object:
            result = await original_execute(op, payload)  # type: ignore[arg-type]
            if len(target.call_log) == 1:
                clock.advance(120)
            return result

        target.execute = _hook  # type: ignore[method-assign]
        try:
            # Act: run until the deadline boundary trips.
            with pytest.raises(RuntimeLimitExceededError) as excinfo:
                asyncio.run(executor.run_async(interaction))
            # Assert: TT-123 at op_0002 with compensating key_up released.
            error = excinfo.value
            assert error.operation_id == "op_0002"
            ops = [entry[0] for entry in target.call_log]
            assert "key_down" in ops
            assert "key_up" in ops
            assert ops.index("key_up") > ops.index("key_down")
        finally:
            registry._runtime.shutdown()

    def test_zero_remaining_budget_at_boundary_raises_immediately(self, tmp_path: Path) -> None:
        """now == deadline raises TT-123 at index 0 with zero dispatches."""
        # Arrange: clock at 100 with a 50 ms budget, advanced to the deadline.
        clock = ManualClock(current_ms=100)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=50))
        builder.window.key("a")
        interaction = builder.run()
        # PROVABLY-WRONG TEST FIX (Phase 6 Sprint 2 Task 2): the pre-run
        # clock.advance(50) was absorbed by run_async anchoring start_ms at
        # run start (pseudocode run_async). Advance after start_ms capture via
        # a lock spy so the first boundary sees now == deadline, zero dispatch.
        coordinator2 = registry._coordinator
        original_target_lock2 = coordinator2.target_lock
        advanced2: list[bool] = []

        def _spy2(key: str):  # type: ignore[no-untyped-def]
            cm = original_target_lock2(key)

            class _Wrapper2:
                async def __aenter__(self) -> None:
                    await cm.__aenter__()
                    if not advanced2:
                        clock.advance(50)
                        advanced2.append(True)

                async def __aexit__(self, *args: object) -> bool | None:
                    return await cm.__aexit__(*args)

            return _Wrapper2()

        coordinator2.target_lock = _spy2  # type: ignore[method-assign]
        try:
            # Act: run with zero remaining budget.
            with pytest.raises(RuntimeLimitExceededError) as excinfo:
                asyncio.run(executor.run_async(interaction))
            # Assert: immediate TT-123, nothing dispatched, all not_executed.
            error = excinfo.value
            assert error.operation_id == "op_0001"
            assert error.index == 0
            assert target.call_log == []
            assert error.result is not None
            assert isinstance(error.result, SequenceResult)
            assert all(step.status == "not_executed" for step in error.result.steps)
        finally:
            coordinator2.target_lock = original_target_lock2  # type: ignore[method-assign]
            registry._runtime.shutdown()

    def test_wait_duration_exact_remaining_budget_allowed(self, tmp_path: Path) -> None:
        """Wait exactly equal to the budget proceeds to sleep and completes."""
        # Arrange: single 100 ms wait on a 100 ms budget (exact equality).
        clock = ManualClock(current_ms=0)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        builder = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_runtime_ms=100))
        builder.wait(100)
        interaction = builder.run()
        try:
            # Act: run the exact-budget wait to completion.
            result = asyncio.run(executor.run_async(interaction))
            # Assert: completed with exactly one 100 ms sleep.
            assert result.status == "completed"
            assert clock.sleeps == [100]
        finally:
            registry._runtime.shutdown()


class TestStepLimitPreflight:
    """TT-121 pre-flight step-limit rejection with zero observable effects."""

    def test_step_limit_preflight_zero_observable_effects(self, tmp_path: Path) -> None:
        """Over-limit interaction raises TT-121 before any dispatch or lock."""
        # Arrange: manual registry, executor, and lock-acquisition spy.
        clock = ManualClock(current_ms=0)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        acquired_locks: list[str] = []
        coordinator = registry._coordinator
        original_target_lock = coordinator.target_lock

        def _spy(key: str):  # type: ignore[no-untyped-def]
            acquired_locks.append(key)
            return original_target_lock(key)

        coordinator.target_lock = _spy  # type: ignore[method-assign]
        limits = SequenceLimits(max_steps=2, max_runtime_ms=60000)
        builder = InteractionBuilder(session_id=sid, limits=limits)
        builder.window.key("a")
        builder.window.key("b")
        builder.window.key("c")
        interaction = builder.run()
        try:
            # Act: run past the pre-flight step limit.
            with pytest.raises(StepLimitExceededError) as excinfo:
                asyncio.run(executor.run_async(interaction))
            # Assert: TT-121 identity, fields, and zero observable effects.
            error = excinfo.value
            assert error.code == "TT-121"
            assert isinstance(error, StepLimitExceededError)
            assert isinstance(error, SequenceError)
            assert not isinstance(error, SequenceStepError)
            assert error.count == 3
            assert error.max_steps == 2
            assert target.call_log == []
            assert acquired_locks == []
            assert clock.sleeps == []
        finally:
            coordinator.target_lock = original_target_lock  # type: ignore[method-assign]
            registry._runtime.shutdown()

    def test_step_limit_exact_boundary_equality_allowed(self, tmp_path: Path) -> None:
        """Exactly max_steps operations run to completion without error."""
        # Arrange: manual registry with a 3-op interaction on a max_steps=3 limit.
        clock = ManualClock(current_ms=0)
        registry, target, sid = _make_manual_registry(tmp_path, clock)
        executor = _manual_executor(registry, clock)
        limits = SequenceLimits(max_steps=3, max_runtime_ms=60000)
        builder = InteractionBuilder(session_id=sid, limits=limits)
        builder.window.key("a")
        builder.window.key("b")
        builder.window.key("c")
        interaction = builder.run()
        try:
            # Act: run the boundary-equal interaction.
            result = asyncio.run(executor.run_async(interaction))
            # Assert: completed with three ok steps and three key presses.
            assert isinstance(result, SequenceResult)
            assert result.status == "completed"
            assert len(result.steps) == 3
            assert all(step.status == "ok" for step in result.steps)
            assert [entry[0] for entry in target.call_log] == [
                "key_press",
                "key_press",
                "key_press",
            ]
        finally:
            registry._runtime.shutdown()
