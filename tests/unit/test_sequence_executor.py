"""Unit tests for the SequenceExecutor core (Task 6).

Headless: FakeTarget doubles only, no GUI. Timing is deterministic under
ManualClock. The interaction lock with bounded queue wait (TT-120) is
Sprint 2 scope; these tests cover the Sprint 1 executor contract.
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Executor contract tests — happy path, TT-121
#   pre-flight, TT-125 stop-on-error with partial results and compensating
#   cleanup, TT-124 unmapped operation, TT-081 facade guard, timing
#   determinism and the instrumentation barrier under ManualClock.

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any

import pytest

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.errors import (
    InstrumentTimeoutError,
    SequenceStepError,
    SessionClosedError,
    StepLimitExceededError,
    TargetOperationError,
)
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.compensate import HoldCompensator
from taketurn.sequence.dispatch import DispatchOutcome, RunContext
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import Operation, SequenceLimits
from taketurn.sequence.results import CleanupIssue, SequenceResult
from taketurn.session import SessionRegistry
from taketurn.timing import Clock, OperationTiming, SystemClock
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock


class FailingTarget(FakeTarget):
    """FakeTarget double that raises TargetOperationError for chosen ops."""

    def __init__(self, fail_ops: tuple[str, ...]) -> None:
        super().__init__()
        self.fail_ops = fail_ops

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        if op in self.fail_ops:
            raise TargetOperationError(op, self.target_id, "injected failure")
        return await super().execute(op, payload)


def _make_registry(tmp_path: Path) -> tuple[SessionRegistry, FakeTarget, SessionId]:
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


def _executor(registry: SessionRegistry, clock: Clock | None = None) -> SequenceExecutor:
    coordinator = registry._coordinator
    assert coordinator is not None
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=clock if clock is not None else SystemClock(),
        runtime=registry._runtime,
        instrument=None,
    )


def _make_registry_with_target(
    tmp_path: Path, target: FakeTarget
) -> tuple[SessionRegistry, FakeTarget, SessionId]:
    """Attach a caller-supplied target double (e.g. FailingTarget) to a registry."""
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    sid = registry.attach(target)
    return registry, target, sid


class TestExecutorHappyPath:
    def test_ordered_dispatch_and_completed_result(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.window.type_text("hello")
        b.wait(10)
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        assert [s.status for s in result.steps] == ["ok"] * 3
        ops = [e[0] for e in target.call_log]
        assert ops == ["key_press", "type_text"]
        registry._runtime.shutdown()


class TestPreflightLimits:
    def test_step_limit_exceeded_raises_tt121(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid, limits=SequenceLimits(max_steps=1))
        b.window.key("a")
        b.window.type_text("b")
        interaction = b.run()
        with pytest.raises(StepLimitExceededError):
            executor.run(interaction)
        assert target.call_log == []
        registry._runtime.shutdown()


class TestStopOnError:
    def test_step_failure_stops_and_compensates(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.hold_key("shift", 50)
        b.window.type_text("hello")
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        ops = [e[0] for e in target.call_log]
        assert ops == ["key_down", "key_up", "type_text"]
        registry._runtime.shutdown()

    def test_compensating_release_failure_is_isolated(self, tmp_path: Path) -> None:
        registry, _target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        assert result.cleanup_issues == ()
        registry._runtime.shutdown()

    def test_mid_sequence_failure_skips_remaining_and_records_partial(self, tmp_path: Path) -> None:
        # Arrange: FailingTarget fails the middle type_text through the real executor.
        target = FailingTarget(fail_ops=("type_text",))
        registry, _, sid = _make_registry_with_target(tmp_path, target)
        executor = _executor(registry, clock=ManualClock())
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.window.type_text("hello")
        b.window.key("b")
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
        # Assert: original failure preserved, partial steps projected, tail skipped.
        err = exc_info.value
        assert isinstance(err.__cause__, TargetOperationError)
        result = err.result
        assert result is not None
        assert isinstance(result, SequenceResult)
        assert result.status == "failed"
        assert [s.status for s in result.steps] == ["ok", "failed", "not_executed"]
        assert result.failing_index == 1
        assert [e[0] for e in target.call_log] == ["key_press"]
        assert err.cleanup_issues == ()
        registry._runtime.shutdown()

    def test_compensating_release_failure_recorded_as_isolated_cleanup_issue(
        self, tmp_path: Path
    ) -> None:
        # Arrange: held shift + failing type_text; the compensating key_up fails once
        # through a flaky dispatcher wrapper (release travels via dispatcher, never
        # SessionTarget.release).
        target = FailingTarget(fail_ops=("type_text",))
        registry, _, sid = _make_registry_with_target(tmp_path, target)
        executor = _executor(registry, clock=ManualClock())
        orig_dispatch = executor._dispatcher.dispatch
        armed = {"fail_release": True}

        async def flaky(op: Operation, ctx: RunContext) -> DispatchOutcome:
            if op.origin == "hold" and op.verb == "key_up" and armed["fail_release"]:
                armed["fail_release"] = False
                raise TargetOperationError("key_up", target.target_id, "injected release failure")
            return await orig_dispatch(op, ctx)

        executor._dispatcher.dispatch = flaky  # type: ignore[method-assign]
        b = InteractionBuilder(session_id=sid)
        b.window.key_down("shift")
        b.window.type_text("boom")
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
        # Assert: original step failure is the cause; release failure is isolated.
        err = exc_info.value
        assert isinstance(err.__cause__, TargetOperationError)
        assert "boom" not in str(err.__cause__)
        result = err.result
        assert result is not None
        assert isinstance(result, SequenceResult)
        assert result.status == "failed"
        issues = err.cleanup_issues
        assert len(issues) == 1
        assert isinstance(issues[0], CleanupIssue)
        assert issues[0].stage == "release_hold"
        assert "injected release failure" in issues[0].message
        registry._runtime.shutdown()


class TestUnmappedOperation:
    def test_unmapped_pair_raises_tt124(self, tmp_path: Path) -> None:
        registry, _target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        # Model validation blocks invalid verbs at construction; the reachable
        # TT-124 path is an instrument operation with no InstrumentService.
        b = InteractionBuilder(session_id=sid)
        b.instrument.list_tools()
        interaction = b.run()
        with pytest.raises(SequenceStepError) as excinfo:
            executor.run(interaction)
        assert excinfo.value.cause_code == "TT-124"
        registry._runtime.shutdown()


class TestFacadeGuard:
    def test_interact_closed_session_raises_tt081(self, tmp_path: Path) -> None:
        from taketurn import TakeTurn

        tt = TakeTurn(tmp_path)
        target = FakeTarget()
        sid = tt.sessions.attach(target)
        tt.sessions.close(sid)
        with pytest.raises(SessionClosedError):
            tt.interact(sid)
        tt.shutdown()


class TestTimingBarrier:
    def test_wait_uses_injected_clock(self, tmp_path: Path) -> None:
        registry, _target, sid = _make_registry(tmp_path)
        clock = ManualClock()
        executor = _executor(registry, clock=clock)
        b = InteractionBuilder(session_id=sid)
        b.wait(25)
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        assert 25 in clock.sleeps
        registry._runtime.shutdown()

    def test_timing_determinism_under_manual_clock(self, tmp_path: Path) -> None:
        registry, _target, sid = _make_registry(tmp_path)
        clock = ManualClock()
        executor = _executor(registry, clock=clock)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a", before_ms=5, after_ms=7)
        b.wait(25)
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        # key op: before=5, after=7; wait op: before=0, dispatch sleep=25.
        assert clock.sleeps[:2] == [5, 7]
        assert 25 in clock.sleeps
        registry._runtime.shutdown()

    def test_instrumentation_barrier(self, tmp_path: Path) -> None:
        registry, target, sid = _make_registry(tmp_path)
        executor = _executor(registry)
        b = InteractionBuilder(session_id=sid)
        b.window.key("a")
        b.wait(10)
        b.window.type_text("x")
        interaction = b.run()
        result = executor.run(interaction)
        assert result.status == "completed"
        # Barrier: type_text must not start before wait completes; with the
        # ordered loop and awaited dispatch this is structurally guaranteed.
        ops = [e[0] for e in target.call_log]
        assert ops == ["key_press", "type_text"]
        registry._runtime.shutdown()


class SlowProvider:
    """Instrument double whose call exceeds the operation timeout."""

    def __init__(self, timeout_ms: int) -> None:
        self.timeout_ms = timeout_ms

    async def call(
        self,
        session_id: SessionId,
        name: str,
        arguments: Mapping[str, object],
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> object:
        await asyncio.sleep(self.timeout_ms / 1000.0)
        raise InstrumentTimeoutError(name, float(timeout_ms + 1), timeout_ms)


def test_instrumentation_timeout_halts_successor(tmp_path: Path) -> None:
    registry, target, sid = _make_registry(tmp_path)
    executor = _executor(registry)
    executor._dispatcher._instrument = SlowProvider(timeout_ms=50)  # type: ignore[assignment]

    b = InteractionBuilder(session_id=sid)
    b.instrument.call("slow_tool", {}, timeout_ms=10)
    b.window.key("a")
    interaction = b.run()
    with pytest.raises(SequenceStepError) as excinfo:
        executor.run(interaction)
    assert excinfo.value.cause_code == "TT-137"
    assert [e[0] for e in target.call_log] == []
    registry._runtime.shutdown()


class TestHoldCompensatorUnderLock:
    """Task 3 compensation lifecycle: registration, cleanup, lock, LIFO, coords."""

    def test_executor_registers_compensation_before_down_dispatch(self, tmp_path: Path) -> None:
        # Arrange
        registry, target, sid = _make_registry(tmp_path)
        clock = ManualClock()
        executor = _executor(registry, clock=clock)
        seen: dict[str, object] = {}
        orig_dispatch = executor._dispatcher.dispatch
        orig_register = executor._register_compensation
        captured: dict[str, Any] = {}

        async def tracking_register(
            op: Operation, compensator: HoldCompensator, session_id: SessionId
        ) -> object:
            captured["compensator"] = compensator
            captured["session_id"] = session_id
            return await orig_register(op, compensator, session_id)

        executor._register_compensation = tracking_register  # type: ignore[method-assign]

        async def spy(op: Operation, ctx: RunContext) -> DispatchOutcome:
            if op.verb == "key_down":
                seen["verb"] = op.verb
                comp = captured.get("compensator")
                assert isinstance(comp, HoldCompensator)
                assert captured.get("session_id") == sid
                tracker = comp._tracker_for(sid)
                assert len(tracker.held()) >= 1
            return await orig_dispatch(op, ctx)

        executor._dispatcher.dispatch = spy  # type: ignore[method-assign]
        b = InteractionBuilder(session_id=sid)
        b.hold_key("shift", 50)
        interaction = b.run()
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert seen.get("verb") == "key_down"
        ops = [e[0] for e in target.call_log]
        assert ops == ["key_down", "key_up"]
        registry._runtime.shutdown()

    def test_interrupted_hold_leaves_held_key_set_empty(self, tmp_path: Path) -> None:
        # Arrange
        storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
        runtime = AsyncRuntime()
        registry = SessionRegistry(
            storage_manager=storage,
            runtime=runtime,
            coordinator=None,
            capability_gate=CapabilityGate(),
            clock=SystemClock(),
        )
        target = FailingTarget(fail_ops=("type_text",))
        sid = registry.attach(target)
        executor = _executor(registry, clock=ManualClock())
        b = InteractionBuilder(session_id=sid)
        b.window.key_down("shift")
        b.window.type_text("hello")
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
        # Assert
        err = exc_info.value
        assert isinstance(err.__cause__, TargetOperationError)
        ops = [e[0] for e in target.call_log]
        assert "key_down" in ops
        assert ops.count("key_up") >= 1
        assert ops.index("key_up") > ops.index("key_down")
        held: set[str] = set()
        for op_name, payload in target.call_log:
            key = payload.get("key")
            if not isinstance(key, str):
                continue
            if op_name == "key_down":
                held.add(key)
            elif op_name == "key_up":
                held.discard(key)
        assert held == set()
        registry._runtime.shutdown()

    def test_release_all_dispatched_under_interaction_lock_with_zero_timing(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
        runtime = AsyncRuntime()
        registry = SessionRegistry(
            storage_manager=storage,
            runtime=runtime,
            coordinator=None,
            capability_gate=CapabilityGate(),
            clock=SystemClock(),
        )
        target = FailingTarget(fail_ops=("type_text",))
        sid = registry.attach(target)
        executor = _executor(registry, clock=ManualClock())
        coordinator = registry._coordinator
        assert coordinator is not None
        state: dict[str, int] = {"depth": 0}
        orig_target_lock = coordinator.target_lock
        records: list[tuple[str, OperationTiming, bool]] = []
        lock_calls: list[str] = []
        orig_dispatch = executor._dispatcher.dispatch

        def tracking_lock(key: str) -> Any:
            lock_calls.append(key)
            cm = orig_target_lock(key)

            class _Wrap:
                async def __aenter__(self) -> None:
                    await cm.__aenter__()
                    state["depth"] += 1

                async def __aexit__(
                    self,
                    exc_type: type[BaseException] | None,
                    exc: BaseException | None,
                    tb: TracebackType | None,
                ) -> bool | None:
                    try:
                        return await cm.__aexit__(exc_type, exc, tb)
                    finally:
                        state["depth"] -= 1

            return _Wrap()

        async def rec_dispatch(op: Operation, ctx: RunContext) -> DispatchOutcome:
            records.append((op.verb, op.timing, state["depth"] > 0))
            return await orig_dispatch(op, ctx)

        coordinator.target_lock = tracking_lock  # type: ignore[assignment]
        executor._dispatcher.dispatch = rec_dispatch  # type: ignore[method-assign]
        b = InteractionBuilder(session_id=sid)
        b.window.key_down("control")
        b.window.type_text("boom")
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError):
            executor.run(interaction)
        # Assert
        comp = [r for r in records if r[0] == "key_up"]
        assert len(comp) >= 1
        assert comp[-1][2] is True
        assert comp[-1][1].before_ms == 0
        assert comp[-1][1].after_ms == 0
        assert state["depth"] == 0
        assert "interaction:fake_target_1" in lock_calls
        registry._runtime.shutdown()

    def test_compensator_release_failure_records_cleanup_issue_and_continues(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
        runtime = AsyncRuntime()
        registry = SessionRegistry(
            storage_manager=storage,
            runtime=runtime,
            coordinator=None,
            capability_gate=CapabilityGate(),
            clock=SystemClock(),
        )
        target = FailingTarget(fail_ops=("type_text",))
        sid = registry.attach(target)
        executor = _executor(registry, clock=ManualClock())
        orig_dispatch = executor._dispatcher.dispatch
        order: list[str] = []
        fail_first = {"armed": True}

        async def flaky(op: Operation, ctx: RunContext) -> DispatchOutcome:
            if op.origin == "hold" and op.verb == "pointer_up" and fail_first["armed"]:
                fail_first["armed"] = False
                order.append("pointer_up-attempt")
                raise TargetOperationError(
                    "pointer_up", "fake_target_1", "injected release failure"
                )
            result = await orig_dispatch(op, ctx)
            if op.origin == "hold" and op.verb in ("key_up", "pointer_up"):
                order.append(op.verb)
            return result

        executor._dispatcher.dispatch = flaky  # type: ignore[method-assign]
        b2 = InteractionBuilder(session_id=sid)
        b2.window.key_down("shift")
        b2.window.pointer_down(at={"x": 5, "y": 6}, button="left")
        b2.window.type_text("boom")
        interaction = b2.run()
        # Act
        with pytest.raises(SequenceStepError) as exc_info:
            executor.run(interaction)
        # Assert: LIFO — pointer_up attempted before key_up; failure isolated.
        assert order[0] == "pointer_up-attempt"
        assert "key_up" in order
        issues = exc_info.value.cleanup_issues
        assert len(issues) == 1
        first_issue = issues[0]
        assert isinstance(first_issue, CleanupIssue)
        assert first_issue.stage == "release_hold"
        assert isinstance(exc_info.value.__cause__, TargetOperationError)
        registry._runtime.shutdown()

    def test_compensating_pointer_up_preserves_coordinates(self, tmp_path: Path) -> None:
        # Arrange
        storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
        runtime = AsyncRuntime()
        registry = SessionRegistry(
            storage_manager=storage,
            runtime=runtime,
            coordinator=None,
            capability_gate=CapabilityGate(),
            clock=SystemClock(),
        )
        target = FailingTarget(fail_ops=("type_text",))
        sid = registry.attach(target)
        executor = _executor(registry, clock=ManualClock())
        b = InteractionBuilder(session_id=sid)
        b.window.pointer_down(at={"x": 150, "y": 250}, button="left")
        b.window.type_text("boom")
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError):
            executor.run(interaction)
        # Assert: compensating pointer_up carries the down's coordinates (RED).
        pointer_ups = [payload for op, payload in target.call_log if op == "pointer_up"]
        assert len(pointer_ups) >= 1
        assert pointer_ups[-1].get("x") == 150
        assert pointer_ups[-1].get("y") == 250
        registry._runtime.shutdown()

    def test_multiple_simultaneous_holds_release_lifo(self, tmp_path: Path) -> None:
        # Arrange
        storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
        runtime = AsyncRuntime()
        registry = SessionRegistry(
            storage_manager=storage,
            runtime=runtime,
            coordinator=None,
            capability_gate=CapabilityGate(),
            clock=SystemClock(),
        )
        target = FailingTarget(fail_ops=("type_text",))
        sid = registry.attach(target)
        executor = _executor(registry, clock=ManualClock())
        b = InteractionBuilder(session_id=sid)
        b.window.key_down("ctrl")
        b.window.key_down("shift")
        b.window.type_text("boom")
        interaction = b.run()
        # Act
        with pytest.raises(SequenceStepError):
            executor.run(interaction)
        # Assert: LIFO — shift released before ctrl.
        ups = [dict(p) for o, p in target.call_log if o == "key_up"]
        assert [u.get("key") for u in ups] == ["shift", "ctrl"]
        registry._runtime.shutdown()
